import logging
from hashlib import sha256
from uuid import uuid4

from django.core.cache import caches
from django.db import transaction
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone
from redis.exceptions import RedisError

from .models import Event, EventList, ListEventAddition

logger = logging.getLogger(__name__)


def cache_call(method, *args, **kwargs):
    try:
        return getattr(caches["overview"], method)(*args, **kwargs)
    except (RedisError, OSError):
        logger.warning("Overview cache unavailable during %s", method)
        return None


def page_key(section, user, keyword, page, period="all"):
    scope = f"lists:{user.pk}" if section == "lists" else "events"
    version = cache_call("get_or_set", scope, lambda: uuid4().hex, timeout=120)
    if version is None:
        return None
    user_version = ""
    if section in ("events", "mine"):
        user_version = cache_call("get_or_set", f"user:{user.pk}", lambda: uuid4().hex, timeout=120)
        if user_version is None:
            return None
    digest = sha256(f"{user.username}\0{period}\0{keyword}\0{page}".encode()).hexdigest()
    return f"overview:v6:{section}:{scope}:{version}:{user_version}:{user.pk}:{digest}"


@receiver(pre_save, sender=EventList)
def remember_owner(sender, instance, using, **kwargs):
    if instance.pk:
        instance._old_owner = sender.objects.using(using).filter(
            pk=instance.pk
        ).values_list("owner_id", flat=True).first()


@receiver(post_save, sender=EventList)
@receiver(post_delete, sender=EventList)
@receiver(post_save, sender=Event)
@receiver(post_delete, sender=Event)
def invalidate(sender, instance, using, **kwargs):
    # Rotating the generation retires all search/page variants, including in-flight writes.
    scopes = {"events"}
    if sender is EventList:
        owners = {instance.owner_id, getattr(instance, "_old_owner", None)}
        scopes = {f"lists:{owner}" for owner in owners if owner is not None}
    transaction.on_commit(lambda: cache_call("delete_many", list(scopes)), using=using)


@receiver(post_delete, sender="tixtar.EventRecord")
def remove_record_poster(sender, instance, using, **kwargs):
    from apps.core.files import delete_stored_file
    if instance.poster_key:
        transaction.on_commit(lambda: delete_stored_file(instance.poster_key, instance.poster_on_r2), using=using)


@receiver(m2m_changed, sender=EventList.events.through)
def track_list_additions(sender, instance, action, reverse, pk_set, using, **kwargs):
    if action != "post_add" or not pk_set:
        return
    now = timezone.now()
    entries = [
        ListEventAddition(event_list_id=pk if reverse else instance.pk,
                          event_id=instance.pk if reverse else pk, added_at=now)
        for pk in pk_set
    ]
    ListEventAddition.objects.using(using).bulk_create(
        entries, update_conflicts=True, update_fields=["added_at"],
        unique_fields=["event_list", "event"],
    )
