import re
from datetime import date, timedelta
from django.db.models import Count, Q, F, OuterRef, Exists, Subquery
from django.utils import timezone

from .models import DirectoryName, Event, EventRecord, Plan, ShowPhoto

_ROLE_LABEL = (
    r"主持人?|司儀|出席演員|演員|歌手|演出藝人|藝人|表演者|表演嘉賓|特別嘉賓|特別來賓"
    r"|嘉賓|來賓|開場嘉賓|暖場嘉賓|樂團|舞者|壓軸"
    r"|MC|Host|Hosts|Artist|Artists|Singer|Singers|Actor|Actors|Actress|Lineup|Guest|Guests|Opening|DJ|Special\s+Guest"
)
_ROLE_PREFIX_RE = re.compile(
    rf"(?:^|[、，,\s;/|；｜]+)(?:{_ROLE_LABEL})\s*[:：]\s*",
    re.IGNORECASE,
)
_INLINE_NUMBER_RE = re.compile(r"\s+(?=\d+[.、)）]\s*\S)")
_LIST_NUMBER_RE = re.compile(r"^\d+[.、)）]\s*")


def split_names(text, kind="artist"):
    if not text:
        return []
    if kind == "artist":
        cleaned = _ROLE_PREFIX_RE.sub("、", text)
        cleaned = _INLINE_NUMBER_RE.sub("、", cleaned)
        parts = re.split(r"[、，,\r\n]+", cleaned)
    else:
        parts = re.split(r"[、\r\n]+", text)
    result = []
    seen = set()
    for raw in parts:
        name = _LIST_NUMBER_RE.sub("", raw.strip()).strip() if kind == "artist" else raw.strip()
        if not name:
            continue
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(name)
    return result


def link_people(event):
    if not event.is_public or event.removed:
        event.people.clear()
        return
    people = []
    seen = set()
    for kind in ("artist", "organizer"):
        for name in split_names(getattr(event, kind), kind):
            person = DirectoryName.objects.filter(kind=kind, normalized=name.casefold()).first()
            if not person:
                person, _ = DirectoryName.register(kind, name)
            if person.pk not in seen:
                seen.add(person.pk)
                people.append(person)
    event.people.set(people)


def finished():
    return Q(end_date__lte=timezone.now()) | Q(end_date__isnull=True, event_date__date__lt=timezone.localdate())


def tickets(items, params):
    today = timezone.localdate()
    for key in ("country", "city"):
        value = params.get(key, "").strip()
        if value:
            items = items.filter(**{key+"__icontains": value})
    if params.get("category"):
        items = items.filter(category=params["category"])
    when = params.get("when")
    if when == "today":
        items = items.filter(event_date__date=today)
    elif when == "week":
        monday = today - timedelta(days=today.weekday())
        items = items.filter(event_date__date__range=(monday, monday+timedelta(days=6)))
    elif when == "month":
        items = items.filter(event_date__year=today.year, event_date__month=today.month)
    for name, op in (("start", "gte"), ("end", "lte")):
        if params.get(name):
            try:
                items = items.filter(**{"event_date__date__"+op: date.fromisoformat(params[name])})
            except ValueError:
                return items.none()
    sale = params.get("sale")
    if sale in ("open", "soon"):
        items = items.exclude(finished()).filter(state="", is_free=False, **{
            "ticket_time__gt" if sale == "soon" else "ticket_time__lte":timezone.now()})
    elif sale == "sold":
        items = items.exclude(finished()).filter(state=sale)
    elif sale in ("cancelled","postponed"):
        items = items.filter(state=sale)
    if params.get("price") in ("free","paid"):
        items = items.filter(is_free=params["price"]=="free")
    return items


def cards(items, user):
    plan = Plan.objects.filter(owner=user, event_id=OuterRef("pk"))
    return items.annotate(
        saved=Exists(plan.filter(favorite=True)),
        progress=Subquery(plan.filter(calendar_hidden=False).values("status")[:1]),
        has_custom_poster=Exists(plan.exclude(poster_key="")),
    )


def collection(user, mode, pk):
    items = Event.objects.filter(is_public=True, removed=False)
    if mode == "linked":
        return Event.visible(user).filter(eventlist__pk=pk,eventlist__owner=user).order_by("-event_date","-pk")
    if mode == "saved":
        return Event.visible(user).filter(plans__owner=user, plans__favorite=True).order_by("-plans__updated", "-pk")
    if mode == "popular":
        return items.exclude(finished()).exclude(state="cancelled").annotate(
            stars=Count("plans",filter=Q(plans__favorite=True))).order_by("-stars","-created_at","-pk")
    if mode == "sales":
        return items.exclude(finished()).filter(ticket_time__gt=timezone.now(),is_free=False,state="").order_by("ticket_time","pk")
    if mode == "related":
        source = Event.visible(user).filter(pk=pk).first()
        if not source:
            return items.none()
        match = Q(people__in=source.people.all())
        if source.category:
            match |= Q(category=source.category)
        return items.filter(match).exclude(pk=pk).distinct().order_by("-created_at","-pk")
    if mode in ("history","future","attended"):
        items = items.filter(people__pk=pk)
        if mode == "history":
            return items.filter(finished()).order_by("-event_date","-pk")
        if mode == "attended":
            reset = Plan.objects.filter(owner=user, wallet_hidden=True, removed_status="seen").values("event_id")
            return items.filter(Q(eventrecord__event_list__owner=user,eventrecord__date__lte=timezone.localdate()) |
                                Q(plans__owner=user,plans__status="seen")).exclude(
                                    pk__in=reset).distinct().order_by("-event_date","-pk")
        return items.exclude(finished()).order_by(F("event_date").asc(nulls_last=True),"pk")
    return items.none()


def overview(user):
    today = timezone.localdate()
    records = EventRecord.objects.filter(event_list__owner=user)
    visible = Event.visible(user)
    plans = Plan.objects.filter(owner=user,event__in=visible)
    going = visible.filter(Q(pk__in=plans.filter(status__in=["paid","ticket"], calendar_hidden=False).values("event_id")) |
                           Q(pk__in=records.filter(calendar_hidden=False).values("event_id"))).exclude(
                               finished()).exclude(state="cancelled").exclude(
                               pk__in=plans.filter(status__in=["miss","seen"]).values("event")).distinct()
    seen = records.filter(date__lte=today).exclude(
        event__in=plans.filter(status="miss").values("event")
    ).exclude(
        event_id__in=plans.filter(wallet_hidden=True, removed_status="seen").values("event_id"),
        wallet_hidden=True,
    )
    return {
        "next_show": going.filter(event_date__gte=timezone.now()).order_by("event_date","pk").first(),
        "upcoming_count": going.count()+records.filter(event=None,date__gte=today,calendar_hidden=False).count(),
        "seen_count": seen.count()+plans.filter(status="seen").exclude(event__in=seen.exclude(event=None).values("event")).count(),
        "saved_count": plans.filter(favorite=True).count(),
        "following_count": user.following.count(),
        "latest_photo": ShowPhoto.objects.filter(owner=user).order_by("-pk").first(),
        "types": Event.TYPES,
    }
