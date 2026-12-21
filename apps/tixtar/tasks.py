"""Opt-in notifications. A database claim prevents duplicate delivery by workers."""
from datetime import timedelta
import logging

from allauth.account.models import EmailAddress
from celery import shared_task
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.db.models import F
from django.urls import reverse
from django.utils import timezone

from .discovery import finished
from .models import Delivery, Event, Follow, ListEventAddition, Plan, Preferences

logger = logging.getLogger(__name__)


def deliver(user, token, title, text):
    if not user.is_active:
        return
    address = EmailAddress.objects.filter(user=user,verified=True,primary=True).first()
    if not address:
        return
    claim, created = Delivery.objects.get_or_create(owner=user,token=token)
    if not created:
        return
    try:
        if not send_mail("Tixtar ｜ "+title,text+"\n\n可在 Tixtar 的活動、追蹤頁或行事曆取消訂閱。",None,[address.email]):
            claim.delete()
    except Exception:
        claim.delete()
        logger.warning("Tixtar notification could not be sent")


def readable(value):
    return timezone.localtime(value).strftime("%Y/%m/%d %H:%M") if value else "待定"


def notify_followers(now):
    since = now - timedelta(days=1)
    public = Event.objects.filter(is_public=True, removed=False).exclude(finished()).exclude(state="cancelled")
    follows = Follow.objects.filter(notify=True, person__shows__in=public.filter(created_at__gte=since)).distinct()
    for follow in follows.select_related("owner", "person").iterator():
        for event in public.filter(people=follow.person, created_at__gte=max(follow.since, since)):
            announce(follow.owner, event, follow.person.name)

    additions = ListEventAddition.objects.filter(
        added_at__gte=since, event__in=public, event_list__is_public=True,
        event_list__events=F("event_id"), event_list__subscriptions__notify=True,
        event_list__subscriptions__since__lte=F("added_at"),
    ).values_list("pk", "event_list__subscriptions__owner_id")
    eligible = {}
    for addition_id, owner_id in additions.iterator():
        eligible.setdefault(addition_id, set()).add(owner_id)
    if not eligible:
        return
    owners = get_user_model().objects.in_bulk({owner for values in eligible.values() for owner in values})
    for addition in ListEventAddition.objects.filter(pk__in=eligible).select_related("event", "event_list"):
        for owner_id in eligible[addition.pk]:
            owner = owners.get(owner_id)
            if owner:
                announce(owner, addition.event, addition.event_list.name)


def announce(user, event, source):
    url = reverse("tixtar:detail", args=[event.pk])
    link = settings.ACCOUNT_EMAIL_ORIGIN.rstrip("/") + url
    deliver(user, f"new:{event.pk}", "收藏與追蹤有新演出",
            f"{source}\n{event.title}\n{readable(event.event_date)}　{event.venue}\n{link}")


@shared_task
def dispatch_reminders():
    from .hub import schedule
    now = timezone.now()
    local = timezone.localtime(now)
    recent = now-timedelta(minutes=15)
    rows = Plan.objects.filter(calendar_hidden=False).select_related("owner","event").exclude(alerts=[],custom=None)
    for plan in rows.iterator():
        event = plan.event
        if event.removed or (not event.is_public and event.owner_id != plan.owner_id):
            continue
        text = f"{event.title}　{event.venue}\n演出時間 {readable(event.event_date)}\n開賣時間 {readable(event.ticket_time)}"
        if "change" in plan.alerts and event.updated_at > plan.updated and event.updated_at >= recent:
            deliver(plan.owner,f"update:{event.pk}:{event.updated_at.isoformat()}","演出資訊更新",
                    text+"\n"+(event.get_state_display() or "請查看最新公告"))
        if event.state in ("cancelled","postponed"):
            continue
        reminders = []
        if plan.custom:
            reminders.append(("custom",plan.custom,"自訂提醒"))
        for option in plan.alerts:
            if option.startswith("sale") and event.ticket_time and not event.is_free and not event.state:
                reminders.append((option,event.ticket_time-timedelta(minutes=int(option[4:])),"即將開賣"))
            if option.startswith("show") and event.event_date:
                reminders.append((option,event.event_date-timedelta(minutes=int(option[4:])),"演出提醒"))
            if option=="pickup" and plan.status=="paid" and event.event_date and not event.eventrecord_set.filter(
                    event_list__owner=plan.owner,is_ticket_collected=True).exists():
                reminders.append((option,event.event_date-timedelta(days=2),"記得取票"))
        for key, due, title in reminders:
            if max(recent,plan.updated) <= due <= now:
                deliver(plan.owner,f"{event.pk}:{key}:{due.isoformat()}",title,text)
    notify_followers(now)
    if local.weekday()==0 and local.hour==9:
        for pref in Preferences.objects.filter(weekly=True).select_related("owner"):
            shows = schedule(pref.owner).filter(event_date__range=(now,now+timedelta(days=7))).order_by("event_date","pk")
            text = "\n".join(readable(e.event_date)+"　"+e.title for e in shows)
            if text:
                deliver(pref.owner,f"week:{local.date()}","本週演出摘要",text)
