import calendar
from collections import Counter
from datetime import date, timedelta, timezone as utc
from urllib.parse import urlencode

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Case, F, Q, Value, When
from django.db.models.functions import Coalesce, NullIf
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from .forms import EventRecordForm, ReminderForm
from .models import DirectoryName, Event, EventRecord, Follow, Plan, Preferences, Report, ShowPhoto
from .overview_cache import cache_call


def plans(user):
    return Plan.objects.filter(owner=user,event__in=Event.visible(user)).select_related("event")


def records(user):
    return EventRecord.objects.filter(event_list__owner=user)


def calendar_records(user):
    return records(user).filter(calendar_hidden=False).exclude(
        event_id__in=Plan.objects.filter(owner=user, status="miss").values("event_id")
    )


def schedule(user):
    planned = plans(user).filter(calendar_hidden=False).exclude(status__in=["", "miss"])
    return Event.visible(user).filter(
        Q(pk__in=planned.values("event_id")) |
        Q(pk__in=calendar_records(user).values("event_id"))
    ).exclude(state="cancelled")


@transaction.atomic
def set_personal_visibility(user, kind, pk, *, hidden):
    owned_records = records(user)
    flags = {"calendar_hidden": hidden, "wallet_hidden": hidden}
    transaction.on_commit(lambda: cache_call("delete_many", [f"user:{user.pk}"]))
    event_id = pk
    if kind == "record":
        record = get_object_or_404(owned_records, pk=pk)
        event_id = record.event_id
        if event_id is None:
            owned_records.filter(pk=pk).update(**flags)
            return
    elif kind not in ("show", "sale"):
        raise Http404

    event_plans = Plan.objects.filter(owner=user, event_id=event_id)
    if hidden:
        changed = event_plans.update(
            **flags, alerts=[], custom=None,
            status=Case(When(status="seen", then=Value("")), default=F("status")),
            removed_status=Case(When(status="seen", then=Value("seen")), default=F("removed_status")),
        )
    else:
        changed = event_plans.filter(wallet_hidden=True).update(
            **flags, status=Coalesce(NullIf("status", Value("")), F("removed_status")),
            removed_status="",
        )
    changed += owned_records.filter(event_id=event_id).update(**flags)
    if not changed:
        raise Http404


@require_POST
def remove_calendar(request, kind, pk):
    if not request.user.is_authenticated:
        return JsonResponse({}, status=401)
    set_personal_visibility(request.user, kind, pk, hidden=True)
    return JsonResponse({"removed": True})


def times(event):
    start = event.event_date
    end = event.end_date or start + timedelta(hours=2)
    return start, end


def stamp(value):
    return value.astimezone(utc.utc).strftime("%Y%m%dT%H%M%SZ")


@never_cache
def detail(request, pk):
    if request.user.is_authenticated:
        event = get_object_or_404(Event.visible(request.user), pk=pk)
    else:
        event = get_object_or_404(Event.objects.filter(is_public=True, removed=False), pk=pk)
    plan = Plan(owner=None, event=event)
    if request.user.is_authenticated:
        plan = plans(request.user).filter(event=event).first() or Plan(owner=request.user, event=event)
    event.saved, event.progress = plan.favorite, "" if plan.calendar_hidden else plan.status
    event.has_custom_poster = bool(plan.poster_key)
    form = ReminderForm(initial={"alerts": plan.alerts, "custom": plan.custom})
    if request.method == "POST":
        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login
            return redirect_to_login(request.get_full_path())
        action = request.POST.get("action")
        if action == "remove" and event.owner_id == request.user.pk:
            event.removed = True
            event.save(update_fields=["removed", "updated_at"])
            from . import discovery
            discovery.link_people(event)
            messages.success(request, "已下架活動。其他會員的收藏與紀錄仍會保留。")
            return redirect("tixtar:list-list")
        if action == "restore" and event.owner_id == request.user.pk:
            event.removed = False
            event.save(update_fields=["removed", "updated_at"])
            from . import discovery
            discovery.link_people(event)
            messages.success(request, "已重新上架活動。")
            return redirect("tixtar:detail", pk=pk)
        if action == "report" and event.is_public:
            reason = request.POST.get("reason", "").strip()
            if 0 < len(reason) <= 500:
                Report.objects.update_or_create(owner=request.user, event=event, handled=False, defaults={"reason": reason})
                messages.success(request, "已送交管理員審核。")
                return redirect("tixtar:detail", pk=pk)
            messages.error(request, "請輸入 1 至 500 字的回報原因。")
        elif action == "remind":
            form = ReminderForm(request.POST)
            if form.is_valid():
                plan.alerts = form.cleaned_data["alerts"]
                plan.custom = form.cleaned_data["custom"]
                plan.save()
                messages.success(request, "提醒設定已更新。僅寄給已驗證的主要信箱。")
                return redirect("tixtar:detail", pk=pk)
        else:
            raise Http404
    google = ""
    conflict = False
    if event.event_date:
        start, end = times(event)
        google = "https://calendar.google.com/calendar/render?" + urlencode({
            "action": "TEMPLATE", "text": event.title, "dates": stamp(start) + "/" + stamp(end),
            "location": event.city + " " + event.venue})
        if request.user.is_authenticated:
            others = schedule(request.user).exclude(pk=pk).filter(event_date__lt=end).filter(
                Q(end_date__gt=start) | Q(end_date=None, event_date__gt=start - timedelta(hours=2)))
            conflict = others.exists()
    public_related = []
    if not request.user.is_authenticated:
        public_related = list(
            Event.objects.filter(is_public=True, removed=False)
            .exclude(pk=pk)
            .filter(Q(city=event.city) if event.city else Q(category=event.category))
            .order_by("event_date", "pk")[:3]
        )
    return render(request, "tixtar/detail.html", {
        "event": event, "plan": plan, "states": Plan.STATES, "reminders": form, "google": google,
        "conflict": conflict, "related": f"?mode=related&id={pk}",
        "public_related": public_related,
        "map_query": " ".join([event.country, event.city, event.venue]),
    })


@require_POST
@transaction.atomic
def change_plan(request, pk):
    if not request.user.is_authenticated:
        return JsonResponse({},status=401)
    event = get_object_or_404(Event.visible(request.user),pk=pk)
    status = request.POST.get("status")
    favorite = request.POST.get("favorite")
    if status is not None and status not in ["", *dict(Plan.STATES)]:
        return JsonResponse({},status=400)
    plan, _ = Plan.objects.select_for_update().get_or_create(owner=request.user,event=event)
    if favorite is not None:
        plan.favorite = favorite == "1"
    if status is not None:
        plan.status = status
        if status == "seen":
            plan.calendar_hidden = plan.wallet_hidden = False
            plan.removed_status = ""
            records(request.user).filter(
                Q(calendar_hidden=True) | Q(wallet_hidden=True), event=event
            ).update(calendar_hidden=False, wallet_hidden=False)
    plan.save()
    user_scope = f"user:{request.user.pk}"
    transaction.on_commit(lambda: cache_call("delete_many", [user_scope]))
    return JsonResponse({"favorite":plan.favorite,"status":plan.status,
                         "added_to_schedule": status == "seen" and bool(event.event_date) and event.state != "cancelled",
                         "count":plans(request.user).filter(favorite=True).count()})


@require_POST
@login_required
def personal_poster(request, pk):
    event = get_object_or_404(Event.visible(request.user), pk=pk)
    error = update_poster(request, event=event)
    if error:
        messages.error(request, error)
    elif request.POST.get("action") == "reset":
        messages.success(request, "已恢復為預設活動海報。")
    else:
        messages.success(request, "已更新你的個人海報（僅你自己可見）。")
    return redirect("tixtar:detail", pk=pk)


def update_poster(request, *, event=None, record=None):
    from uuid import uuid4
    from botocore.exceptions import BotoCoreError, ClientError
    from django.conf import settings
    from django.core.files.storage import storages
    from PIL import Image
    from apps.core.files import clean_image, delete_stored_file

    key, on_r2 = "", False
    action = request.POST.get("action")
    crop = {}
    if action != "reset" and (action == "crop" or "zoom" in request.POST):
        try:
            crop = {key: int(request.POST[key]) for key in ("x", "y", "zoom")}
            if not (0 <= crop["x"] <= 100 and 0 <= crop["y"] <= 100 and 100 <= crop["zoom"] <= 300):
                raise ValueError
        except (KeyError, ValueError):
            return "取景範圍無效，請重新調整。"
    if action not in ("reset", "crop"):
        try:
            content = clean_image(request.FILES.get("poster"))
        except (ValueError, OSError, Image.DecompressionBombError):
            return "請選擇有效的 JPG、PNG 或 WebP，最多 5 MB、1600 萬像素。"
        on_r2 = settings.R2_ENABLED
        try:
            storage = storages["user_uploads" if on_r2 else "local_uploads"]
            key = storage.save(f"posters/personal/{uuid4().hex}.jpg", content)
        except (BotoCoreError, ClientError, OSError):
            return "個人海報儲存失敗，請稍後再試。"
    try:
        with transaction.atomic():
            fields = ["poster_key", "poster_on_r2"]
            if record is not None:
                target = get_object_or_404(records(request.user).select_for_update(), pk=record.pk)
            else:
                target, _ = Plan.objects.select_for_update().get_or_create(owner=request.user, event=event)
                fields.append("updated")
            old = target.poster_key, target.poster_on_r2
            if action == "crop":
                if not old[0] and not (event and (event.poster_key or event.ticket_art_key)):
                    return "請先選擇海報。"
            else:
                target.poster_key, target.poster_on_r2 = key, on_r2
            target.poster_crop = crop
            target.save(update_fields=[*fields, "poster_crop"])
            if old[0] and action != "crop":
                transaction.on_commit(lambda: delete_stored_file(*old))
            transaction.on_commit(lambda: cache_call("delete_many", [f"user:{request.user.pk}"]))
    except Exception:
        if key:
            delete_stored_file(key, on_r2)
        raise
    return None


def configure_follow(model, notify, **subscription):
    follow, created = model.objects.get_or_create(**subscription, defaults={"notify": notify})
    if not created and follow.notify != notify:
        follow.notify = notify
        follow.since = timezone.now()
        follow.save(update_fields=["notify", "since"])


@never_cache
@require_http_methods(["GET", "POST"])
def profile(request, pk):
    person = get_object_or_404(DirectoryName,pk=pk,kind__in=("artist","organizer"))
    if not request.user.is_authenticated:
        if request.method == "POST":
            from django.contrib.auth.views import redirect_to_login
            return redirect_to_login(request.get_full_path())
        return render(request, "tixtar/profile.html", {"person": person})
    following = Follow.objects.filter(person=person,owner=request.user)
    if request.method == "POST":
        if "remove" in request.POST:
            following.delete()
        else:
            configure_follow(Follow, "notify" in request.POST, person=person, owner=request.user)
        return redirect("tixtar:profile",pk=pk)
    return render(request,"tixtar/profile.html",{"person":person,"follow":following.first()})


@login_required
def journal(request, pk):
    record = get_object_or_404(records(request.user), pk=pk)
    if request.method == "POST" and request.POST.get("action") == "delete":
        list_pk = record.event_list_id
        record.delete()
        messages.success(request, "已刪除參加紀錄。")
        if list_pk:
            return redirect("tixtar:list-detail", pk=list_pk)
        return redirect("tixtar:list-list")
    visible = Event.visible(request.user).filter(removed=False)
    original_id = record.event_id
    selected = visible.filter(pk=original_id).first() if original_id else None
    initial = {}
    event_id = request.GET.get("event_id", "")
    if request.method == "GET" and event_id.isdecimal() and len(event_id) < 19:
        new_event = visible.filter(pk=int(event_id)).first()
        if new_event:
            selected = new_event
            initial.update(venue=selected.venue, date=timezone.localdate(selected.event_date) if selected.event_date else None)

    data = request.POST.copy() if request.method == "POST" else None
    if data is not None:
        data.setdefault("date", record.date.isoformat())
        data.setdefault("venue", record.venue)
    form = EventRecordForm(data, instance=record, initial=initial)
    del form.fields["photo"], form.fields["event_title"]
    form.fields["date"].widget = forms.DateInput(format="%Y-%m-%d", attrs={"type":"date"})
    form.fields["event"].queryset = visible
    form.fields["event"].widget = forms.HiddenInput()
    # Preserve manual records and links to events that are no longer visible.
    if data is not None and not data.get("event"):
        del form.fields["event"]
    if form.is_bound:
        valid = form.is_valid()
        selected = form.cleaned_data.get("event") or selected
        if valid:
            with transaction.atomic():
                if selected and selected.pk != original_id:
                    record.event_title = selected.title
                    record.event_list.events.add(selected)
                form.save()
                if (selected and original_id and selected.pk != original_id
                        and record.event_list.name == "我的參加紀錄"
                        and not record.event_list.records.filter(event_id=original_id).exists()):
                    record.event_list.events.remove(original_id)
            messages.success(request, "參加紀錄與花費已儲存。")
            return redirect("tixtar:journal", pk=pk)
    return render(request, "tixtar/journal.html", {"form":form, "record":record, "selected_event":selected})


def year_for(request):
    value = request.GET.get("year","")
    return int(value) if value.isdecimal() and len(value)==4 and 1900<=int(value)<=9998 else timezone.localdate().year


@login_required
@never_cache
def recap(request):
    user = request.user
    year = year_for(request)
    pref, _ = Preferences.objects.get_or_create(owner=user)
    if request.method == "POST":
        budget = request.POST.get("budget","")
        if budget.isdecimal() and len(budget)<=10:
            pref.budgets[str(year)] = int(budget)
            pref.save(update_fields=["budgets"])
            messages.success(request, f"{year} 年度預算已更新。")
        else:
            messages.error(request, "請輸入有效的非負整數預算金額（最多 10 位數）。")
        return redirect(request.get_full_path())
    today = timezone.localdate()
    rows = records(user).filter(date__year=year)
    skipped = set(plans(user).filter(status="miss").values_list("event_id",flat=True))
    shows = Event.visible(user).filter(eventrecord__in=rows).distinct()
    lookup = {e.pk:e for e in shows}
    cities, venues, artists = set(), set(), Counter()
    total = month = count = 0
    for row in rows.iterator():
        event = lookup.get(row.event_id)
        total += row.total
        if row.date.month == today.month:
            month += row.total
        if row.date > today or row.event_id in skipped:
            continue
        count += 1
        if event and event.city:
            cities.add(event.city)
        if row.venue:
            venues.add(row.venue)
        if event:
            from .discovery import split_names
            artists.update(split_names(event.artist, "artist"))
    photo_count = ShowPhoto.objects.filter(owner=user).filter(
        Q(record__in=rows) | Q(record=None,event__in=Event.visible(user).filter(event_date__year=year)) |
        Q(record=None,event=None,created_at__year=year)).count()
    budget = pref.budgets.get(str(year),0)
    return render(request,"tixtar/recap.html",{
        "year":year,"total":total,"month":month,"month_no":today.month,"count":count,
        "avg":round(total/max(1,rows.count())), "budget":budget, "remaining":budget-total,
        "artist_count":len(artists),"top":artists.most_common(1)[0][0] if artists else "尚無紀錄",
        "cities":len(cities),"venues":len(venues),"photo_count":photo_count,
    })


@never_cache
def calendar_view(request):
    from django.urls import reverse
    if request.method == "POST" or request.GET.get("calendar_scope") == "mine":
        if request.method == "POST":
            return personal_calendar(request)
        return redirect(reverse("tixtar:personal-calendar", query=request.GET))
    return redirect(reverse("tixtar:explore", fragment="public-calendar"))


@login_required
@never_cache
def personal_calendar(request):
    pref, _ = Preferences.objects.get_or_create(owner=request.user)
    if request.method == "POST":
        pref.weekly = "weekly" in request.POST
        pref.save(update_fields=["weekly"])
        return redirect("tixtar:personal-calendar")
    return render(request, "tixtar/calendar.html", {"pref": pref, "personal": True})


def ical_text(value):
    return (value or "").replace("\\","\\\\").replace("\r","").replace("\n","\\n").replace(",","\\,").replace(";","\\;")


def fold(line):
    out = ""
    length = 0
    for char in line:
        size = len(char.encode())
        if length + size > 75:
            out += "\r\n "
            length = 1
        out += char
        length += size
    return out


@login_required
@never_cache
def export_calendar(request):
    lines = ["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Tixtar//Shows//ZH"]
    stamp_now = stamp(timezone.now())
    def add(key,title,venue,start,end):
        lines.extend(["BEGIN:VEVENT","UID:"+key+"@tixtar","DTSTAMP:"+stamp_now,
                      "DTSTART"+start,"DTEND"+end,"SUMMARY:"+ical_text(title),
                      "LOCATION:"+ical_text(venue),"END:VEVENT"])
    items = schedule(request.user).filter(event_date__isnull=False)
    for event in items.iterator():
        start,end = times(event)
        add("show-"+str(event.pk),event.title,event.venue,":"+stamp(start),":"+stamp(end))
    for r in calendar_records(request.user).exclude(event__in=items).iterator():
        add("record-"+str(r.pk),r.event_title,r.venue,";VALUE=DATE:"+r.date.strftime("%Y%m%d"),
            ";VALUE=DATE:"+(r.date+timedelta(days=1)).strftime("%Y%m%d"))
    lines.append("END:VCALENDAR")
    response = HttpResponse("\r\n".join(map(fold,lines))+"\r\n",content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="tixtar.ics"'
    return response


def calendar_rows(user, params):
    from django.db.models import F, Value
    from django.db.models.functions import TruncDate
    try:
        day = date.fromisoformat(params.get("day",""))
        if not 1900 <= day.year <= 9998:
            raise ValueError
    except ValueError:
        day = timezone.localdate()
    week = params.get("view") == "week"
    start = day-timedelta(days=day.weekday()) if week else day.replace(day=1)
    end = start + timedelta(days=6 if week else calendar.monthrange(day.year, day.month)[1]-1)
    personal = params.get("scope") == "mine"
    shows = schedule(user) if personal else Event.objects.filter(is_public=True, removed=False).exclude(state="cancelled")
    fields = ("day","kind","ref","label","place","sorttime")
    def entries(field, kind):
        return shows.filter(**{field+"__date__range":(start,end)}).order_by().annotate(
            day=TruncDate(field),kind=Value(kind),ref=F("pk"),label=F("title"),place=F("venue"),
            sorttime=F(field)).values(*fields)
    from django.db.models import DateTimeField
    parts = [entries("ticket_time","sale")]
    if personal:
        other = calendar_records(user).exclude(event__in=shows.filter(event_date__isnull=False)).filter(
            date__range=(start,end)).order_by().annotate(day=F("date"),kind=Value("record"),ref=F("pk"),
            label=F("event_title"),place=F("venue"),sorttime=Value(None,output_field=DateTimeField())).values(*fields)
        parts.append(other)
    rows = entries("event_date","show").union(*parts,all=True).order_by(
        "day","sorttime","kind","ref")
    return rows, {"personal":personal,"start":start,"end":end,"week":week,"agenda":params.get("view")=="agenda"}


def calendar_cells(user, page, info):
    from collections import defaultdict
    by_day = defaultdict(list)
    ids = [row["ref"] for row in page if row["kind"]!="record"]
    support = set(Event.objects.filter(pk__in=ids, category="應援活動").values_list("pk", flat=True))
    state = {p.event_id:p for p in plans(user).filter(event_id__in=ids)} if info["personal"] else {}
    for entry in page:
        pk = entry["ref"]
        if entry["kind"] == "show":
            item = state.get(pk)
            if item:
                entry["state"] = item.status or "wish"
            if pk in support:
                entry["state"] = "support"
        if entry["day"] < timezone.localdate():
            entry["state"] = "past"
        by_day[entry["day"]].append(entry)
    day = info["start"]
    cells = [] if info["agenda"] else [None]*day.weekday()
    while day <= info["end"]:
        if not info["agenda"] or day in by_day:
            cells.append((day,by_day[day]))
        day += timedelta(days=1)
    return cells


def upcoming_record(user, *, hidden=False):
    from .discovery import finished
    today = timezone.localdate()
    status_field = "removed_status" if hidden else "status"
    seen = Plan.objects.filter(owner=user, **{status_field: "seen"}).values("event_id")
    return (Q(date__gt=today) | Q(date=today, event__in=Event.visible(user).exclude(finished()))) & ~Q(event_id__in=seen)


def ticket_stubs(user, keyword="", *, year=None, upcoming=False, focus=0, hidden=False):
    parts = []
    for future in ((True, False) if upcoming is None else (upcoming,)):
        parts.extend(_ticket_parts(user, keyword, year, future, focus, hidden))
    if upcoming is None:
        parts.extend(_ticket_parts(user, keyword, year, False, focus, hidden, missed=True))
    return parts[0].union(*parts[1:], all=True).order_by(
        "priority", "-future", "future_day", "-day", "source", "-ref")


def _ticket_parts(user, keyword, year, upcoming, focus, hidden, missed=False):
    """Use the member's attendance dates, then fill gaps with explicitly attended shows."""
    from django.db.models import CharField, Min
    from django.db.models.functions import TruncDate

    today = timezone.localdate()
    visible = Event.visible(user)
    from .discovery import finished
    status_field = "removed_status" if hidden else "status"
    absent = Plan.objects.filter(owner=user, status="miss").values("event_id")
    entries = records(user)
    shows = visible.filter(event_date__isnull=False)
    if not missed:
        entries = entries.exclude(event_id__in=absent)
    if missed:
        entries = entries.filter(event_id__in=absent).exclude(event__in=visible.filter(state="cancelled"))
        shows = shows.filter(pk__in=absent).exclude(state="cancelled")
    elif year is not None:
        reset = Plan.objects.filter(owner=user, wallet_hidden=True, removed_status="seen").values("event_id")
        entries = entries.filter(date__year=year, date__lte=today).exclude(event_id__in=reset, wallet_hidden=True)
        shows = shows.filter(event_date__year=year, event_date__date__lte=today,
                             plans__owner=user, plans__status="seen")
    else:
        entries = entries.exclude(event__in=visible.filter(state="cancelled"))
        later = upcoming_record(user, hidden=hidden)
        if upcoming:
            entries = entries.filter(later)
            shows = shows.filter(plans__owner=user, plans__status__in=["paid", "ticket"]).exclude(
                finished()).exclude(state="cancelled")
        else:
            entries = entries.exclude(later)
            shows = visible.filter(plans__owner=user, **{f"plans__{status_field}": "seen"}).exclude(state="cancelled")

    first = entries.exclude(event=None).values("event_id", "date").annotate(first=Min("pk")).values("first")
    rows = entries.filter(Q(event=None) | Q(pk__in=first))
    if year is None:
        # Filter after de-duplication so a second record cannot replace a hidden stub.
        rows = rows.filter(wallet_hidden=hidden)
        shows = shows.filter(pk__in=Plan.objects.filter(owner=user, wallet_hidden=hidden).values("event_id"))
    shows = shows.exclude(pk__in=records(user).exclude(event=None).values("event_id"))

    def safe(field):
        return Case(When(event__in=visible, then=F("event__"+field)), default=Value(""), output_field=CharField())

    rows = rows.annotate(
        day=F("date"), source=Value("record"), ref=F("pk"), label=F("event_title"),
        act=safe("artist"), place=Coalesce(NullIf("venue",Value("")),safe("venue")),
        genre=safe("category"), code=F("event_id"),
    )
    shows = shows.annotate(
        day=TruncDate("event_date"), source=Value("show"), ref=F("pk"), label=F("title"),
        act=F("artist"), place=F("venue"), genre=F("category"), code=F("pk"),
    )
    if keyword:
        match = Q(label__icontains=keyword) | Q(act__icontains=keyword) | Q(place__icontains=keyword)
        rows, shows = rows.filter(match), shows.filter(match)
    rows = rows.annotate(priority=Case(When(pk=focus, then=Value(0)), default=Value(1)))
    shows = shows.annotate(priority=Value(1))
    fields = ("day","source","ref","label","act","place","genre","code","priority","future","future_day","attendance")
    from django.db.models import DateField
    label = "未能參加" if missed else ("即將參加" if upcoming else "已參加")
    return [query.annotate(
        future=Value(upcoming), attendance=Value(label),
        future_day=F("day") if upcoming else Value(None, output_field=DateField())
    ).values(*fields) for query in (rows, shows)]
