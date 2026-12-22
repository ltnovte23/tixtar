from datetime import timedelta
from hashlib import sha256
import logging
from uuid import uuid4
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.files.storage import storages
from django.db import transaction
from django.db.models import F, OuterRef, Q, Subquery
from django.http import FileResponse, Http404
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.template.loader import render_to_string
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods
from django.shortcuts import get_object_or_404, render
from django.urls import Resolver404, resolve, reverse, reverse_lazy
from django.views.generic import TemplateView, DetailView, CreateView, UpdateView
from django.contrib.auth.mixins import LoginRequiredMixin

from .models import DirectoryName, SupportGroup, Event, EventList, EventRecord, ListFollow, ShowPhoto
from apps.core.files import delete_stored_file, save_photo
from . import discovery, hub
from .models import Plan
from .overview_cache import cache_call, page_key
from .forms import EventCreateForm, EventForm, EventListForm, EventRecordForm

PAGE_SIZE = 9
logger = logging.getLogger(__name__)


def with_list_cover_fallback(lists):
    posters = Event.objects.filter(
        eventlist=OuterRef("pk"), is_public=True, removed=False,
    ).exclude(poster_key="")
    if not settings.R2_ENABLED:
        posters = posters.filter(poster_on_r2=False)
    return lists.annotate(
        cover_event_id=Subquery(posters.order_by("pk").values("pk")[:1])
    )


def attach_public_posters(page):
    if not settings.R2_ENABLED:
        return
    covers = [
        (event, "public-poster:v1:" + sha256(event.poster_key.encode()).hexdigest())
        for event in page
        if event.is_public and not event.removed and event.poster_on_r2 and event.poster_key
        and not getattr(event, "has_custom_poster", False)
    ]
    if not covers:
        return
    urls = cache_call("get_many", [key for _, key in covers]) or {}
    generated = {}
    for event, key in covers:
        if key not in urls and key not in generated:
            try:
                # An absolute expiry also bounds browser caching for lazy-loaded images.
                generated[key] = storages["user_uploads"].url(
                    event.poster_key,
                    expire=60,
                    parameters={
                        "ResponseCacheControl": "private, must-revalidate",
                        "ResponseExpires": timezone.now() + timedelta(seconds=30),
                    },
                )
            except (BotoCoreError, ClientError, OSError):
                logger.warning("Unable to sign public poster for event %s", event.pk)
        event.public_poster_url = urls.get(key) or generated.get(key)
    if generated:
        cache_call("set_many", generated, timeout=20)


@never_cache
@require_GET
def explore(request):
    return render(request, "tixtar/explore.html", {"types": Event.TYPES})


class EventListListView(LoginRequiredMixin, TemplateView):
    template_name = "tixtar/event_list_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs, **discovery.overview(self.request.user))
        context["attendance_list"] = EventList.objects.filter(
            owner=self.request.user, name="我的參加紀錄"
        ).order_by("pk").values_list("pk", flat=True).first()
        return context


@never_cache
@require_GET
def overview_page(request, *, section):
    public_calendar = section == "calendar" and request.GET.get("scope", "public") == "public"
    mode = request.GET.get("mode", "")
    public_directory = section == "people" and mode != "following"
    public_profile = section == "collection" and mode in ("future", "history")
    if not request.user.is_authenticated and not (public_calendar or public_directory or public_profile) and section not in ("public-events", "public-lists", "list-shows"):
        return JsonResponse({"error": "login_required"}, status=401)

    keyword = request.GET.get("q", "").strip()
    period = request.GET.get("period", "all")
    pk = request.GET.get("id", "")
    pk = int(pk) if pk.isdecimal() and len(pk)<18 else 0
    extra = {}
    if section == "stubs":
        items = hub.ticket_stubs(request.user, keyword, year=hub.year_for(request))
    elif section == "wallet":
        upcoming = None if mode in ("all", "removed") else mode != "attended"
        items = hub.ticket_stubs(request.user, keyword, upcoming=upcoming, focus=pk, hidden=mode == "removed")
        extra["upcoming"] = upcoming
    elif section == "calendar":
        items, extra = hub.calendar_rows(request.user,request.GET)
    elif section == "journal":
        items = hub.records(request.user).order_by("-date","-pk")
        if mode == "linked":
            items = items.filter(event_list_id=pk)
        if request.GET.get("year"):
            items = items.filter(date__year=hub.year_for(request))
        if keyword:
            items = items.filter(Q(event_title__icontains=keyword) | Q(venue__icontains=keyword))
    elif section == "expenses":
        from django.db.models import Sum, Case, When, Value, CharField
        items = hub.records(request.user).filter(date__year=hub.year_for(request)).annotate(
            act=Case(When(event__in=Event.visible(request.user),then=F("event__artist")),
                     default=Value(""),output_field=CharField()))
        amount = sum(F(field) for field in EventRecord.COSTS)
        extra["spent"] = items.aggregate(total=Sum(amount))["total"] or 0
        items = items.values("act").annotate(amount=Sum(amount)).order_by("-amount","act")
    elif section == "collection":
        items = discovery.collection(request.user, mode, pk)
        if keyword:
            items = items.filter(Q(title__icontains=keyword) | Q(artist__icontains=keyword))
    elif section == "people":
        items = DirectoryName.objects.filter(kind__in=("artist","organizer")).order_by("name","pk")
        if mode == "following":
            items = items.filter(followers=request.user)
        if keyword:
            items = items.filter(Q(normalized__contains=keyword.casefold()) | Q(aliases__icontains=keyword))
    elif section in ("albums","photos"):
        from django.db.models import Count, Case, When, Value, CharField
        from django.db.models.functions import ExtractYear, Coalesce
        visible = Event.visible(request.user)
        items = ShowPhoto.objects.filter(owner=request.user).annotate(
            performance=Case(When(record__event_list__owner=request.user,then=F("record__event_title")),
                             When(event__in=visible,then=F("event__title")),default=Value(""),output_field=CharField()),
            performer=Case(When(record__event__in=visible,record__event_list__owner=request.user,then=F("record__event__artist")),
                           When(event__in=visible,then=F("event__artist")),default=Value(""),output_field=CharField()),
            season=Coalesce(ExtractYear("record__date"),ExtractYear("event__event_date"),ExtractYear("created_at")))
        if keyword:
            items=items.filter(Q(performance__icontains=keyword)|Q(performer__icontains=keyword))
        if section == "albums":
            items=items.values("season","performer","performance").annotate(size=Count("pk")).order_by(
                "-season","performer","performance")
        else:
            items = items.select_related("event","record__event_list").order_by("-pk")
            if request.GET.get("kind"):
                items = items.filter(kind=request.GET["kind"])
            if request.GET.get("album"):
                album = request.GET["album"]
                items = items.filter(performance=album[1:] if album.startswith(":") else album, performer=request.GET.get("performer", ""))
            year = request.GET.get("year","")
            if year.isdecimal() and len(year)==4 and 1900 <= int(year) <= 9998:
                items = items.filter(season=int(year))
        record_id = request.GET.get("record")
        if section=="photos" and record_id:
            items = items.filter(record_id=record_id) if record_id.isdigit() else items.none()
    elif section == "choices" and period == "records":
        items = EventRecord.objects.filter(event_list__owner=request.user).order_by("-date", "-pk")
        if keyword:
            items = items.filter(Q(event_title__icontains=keyword) | Q(venue__icontains=keyword) |
                                 Q(event__in=Event.visible(request.user).filter(artist__icontains=keyword)))
    elif section in ("public-lists", "saved-lists"):
        items = with_list_cover_fallback(EventList.objects.filter(is_public=True)).order_by("-created_at", "-pk")
        if section == "saved-lists":
            items = items.filter(subscriptions__owner=request.user)
        if keyword:
            items = items.filter(name__icontains=keyword)
    elif section in ("lists", "list-targets"):
        items = EventList.objects.filter(owner=request.user).select_related("owner").order_by("-created_at", "-pk")
        if keyword:
            items = items.filter(name__icontains=keyword)
    else:
        items = Event.objects.filter(is_public=True, removed=False)
        if section == "mine":
            items = Event.objects.filter(owner=request.user)
        elif section == "choices":
            items = Event.visible(request.user)
        elif section in ("list-options","record-options"):
            items = Event.visible(request.user).filter(removed=False)
        elif section == "list-shows":
            group = get_object_or_404(EventList, pk=pk, is_public=True)
            items = items.filter(eventlist=group)
        elif period == "undated":
            items = items.filter(event_date__isnull=True, end_date__isnull=True)
        elif period in ("past", "upcoming"):
            ended = discovery.finished()
            if period == "past":
                items = items.filter(ended)
            else:
                items = items.exclude(ended).filter(Q(event_date__isnull=False) | Q(end_date__isnull=False))
        if section in ("events", "public-events"):
            items = discovery.tickets(items, request.GET)
        if keyword:
            items = items.filter(Q(people__aliases__icontains=keyword) | Q(country__icontains=keyword) | Q(title__icontains=keyword) | Q(artist__icontains=keyword) |
                                 Q(organizer__icontains=keyword) | Q(category__icontains=keyword) |
                                 Q(city__icontains=keyword) | Q(venue__icontains=keyword)).distinct()
        if section == "mine":
            items = items.order_by("-created_at", "-pk")
        elif period == "past":
            items = items.order_by(F("event_date").desc(nulls_last=True), "-pk")
        else:
            items = items.order_by(F("event_date").asc(nulls_last=True), "pk")

    if request.user.is_authenticated and section in ("events", "collection", "mine", "public-events"):
        items = discovery.cards(items, request.user)
    number = request.GET.get("page", "1")
    # Time-sensitive filters and private photo data must not reuse cached HTML.
    key = None
    if section in ("lists", "mine") or (section == "events" and period in ("all", "upcoming", "past", "undated") and set(request.GET) <= {"period", "q", "page"}):
        key = page_key(section, request.user, keyword, number, period=period)
    if key:
        cached = cache_call("get", key)
        if cached is not None:
            return JsonResponse(cached)

    if section == "calendar" and not extra["agenda"]:
        # Month and week views need every appointment in the visible date range.
        rows = list(items)
        page = Paginator(rows, max(1, len(rows))).get_page(1)
    else:
        page = Paginator(items, PAGE_SIZE).get_page(number)
    if section == "calendar":
        extra["cells"] = hub.calendar_cells(request.user, page, extra)
    partial = "events" if section in ("mine","collection","public-events") else section
    if section in ("wallet", "stubs"):
        attach_wallet_posters(request.user, page)
        partial = "stubs"
    elif section == "record-options":
        partial = "list-options"
    elif section in ("public-lists", "saved-lists"):
        partial = "lists"
    elif section == "list-shows":
        partial = "events"
    elif section == "public-events":
        attach_public_posters(page)
    html = render_to_string(
        f"tixtar/partials/{partial}.html",
        {"page": page, "keyword": keyword, "section": section, "period": period, "mode": mode, "states":Plan.STATES, **extra},
        request=request,
    )
    payload = {
        "html": html,
        "page": page.number,
        "pages": page.paginator.num_pages,
        "total": page.paginator.count,
    }
    if section == "calendar" and extra["personal"]:
        payload["stats"] = render_to_string("tixtar/partials/stats.html", discovery.overview(request.user), request=request)
    if key:
        cache_call("set", key, payload)
    return JsonResponse(payload)


class OwnedListMixin(LoginRequiredMixin):
    def get_queryset(self):
        return super().get_queryset().filter(owner=self.request.user)


@never_cache
@require_GET
def list_cover(request, pk):
    group = get_object_or_404(EventList.visible(request.user), pk=pk)
    if not group.cover_key or (group.cover_on_r2 and not settings.R2_ENABLED):
        raise Http404
    storage = storages["user_uploads" if group.cover_on_r2 else "local_uploads"]
    try:
        return FileResponse(storage.open(group.cover_key, "rb"), content_type="image/jpeg")
    except (FileNotFoundError, ClientError):
        raise Http404


class EventListDetailView(DetailView):
    def get_queryset(self):
        return with_list_cover_fallback(EventList.visible(self.request.user))

    def get_template_names(self):
        if self.object.owner_id != self.request.user.pk:
            return ["tixtar/public_list.html"]
        return super().get_template_names()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.request.user.is_authenticated and self.object.is_public:
            context["list_follow"] = ListFollow.objects.filter(
                event_list=self.object, owner=self.request.user,
            ).first()
        return context

    model = EventList
    template_name = 'tixtar/event_list_detail.html'
    context_object_name = 'event_list'


@login_required
@require_http_methods(["POST"])
def follow_list(request, pk):
    group = get_object_or_404(EventList, pk=pk, is_public=True)
    follows = ListFollow.objects.filter(event_list=group, owner=request.user)
    if "remove" in request.POST:
        follows.delete()
    else:
        hub.configure_follow(ListFollow, "notify" in request.POST, event_list=group, owner=request.user)
    return redirect("tixtar:list-detail", pk=pk)



class VisibleEventChoices:
    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        field = "events" if "events" in form.fields else "event"
        form.fields[field].queryset = Event.visible(self.request.user)
        return form


class ListEditor(VisibleEventChoices):
    model = EventList
    form_class = EventListForm
    template_name = "tixtar/event_list_form.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        form = context["form"]
        field = form.fields["events"]
        if form.is_bound:
            ids = [int(x) for x in self.request.POST.getlist("events") if x.isdecimal() and len(x)<19]
            selected = field.queryset.filter(pk__in=ids)
        else:
            selected = field.queryset.filter(eventlist=self.object) if self.object else field.queryset.none()
        context["selected"] = selected.order_by("title", "pk")
        return context

    def form_valid(self, form):
        group = form.instance
        group.owner = self.request.user
        old = group.cover_key, group.cover_on_r2
        image = form.cleaned_data["cover"]
        if image:
            try:
                group.cover_key = save_photo(image)
                group.cover_on_r2 = settings.R2_ENABLED
            except (OSError, BotoCoreError, ClientError):
                form.add_error("cover", "封面儲存失敗，請稍後再試。")
                return self.form_invalid(form)
        elif form.cleaned_data["remove_cover"]:
            group.cover_key, group.cover_on_r2 = "", False
        try:
            with transaction.atomic():
                response = super().form_valid(form)
                if old[0] and old[0] != group.cover_key:
                    transaction.on_commit(lambda: delete_stored_file(*old))
                return response
        except Exception:
            if image:
                delete_stored_file(group.cover_key, group.cover_on_r2)
            raise

    def get_success_url(self):
        return reverse("tixtar:list-detail", kwargs={"pk": self.object.pk})


class EventListCreateView(LoginRequiredMixin, ListEditor, CreateView):
    pass


class EventListUpdateView(OwnedListMixin, ListEditor, UpdateView):
    def form_valid(self, form):
        if self.request.POST.get("publish") == "1":
            form.instance.is_public = True
        return super().form_valid(form)


@never_cache
@require_http_methods(["GET", "POST"])
def names(request, field):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "login_required"}, status=401)
    if field not in dict(DirectoryName._meta.get_field("kind").choices):
        raise Http404
    directory = DirectoryName.objects.filter(kind=field)
    if request.method == "POST":
        name = " ".join(request.POST.get("name", "").split())
        limit = Event._meta.get_field(field).max_length
        if not name or len(name) > limit or "\x00" in name:
            return JsonResponse({"error": f"請輸入 1 至 {limit} 字的名稱。"}, status=400)
        existing = Event.objects.filter(is_public=True, removed=False, **{field + "__iexact": name}).order_by("pk")
        canonical = existing.values_list(field, flat=True).first() or name
        entry, created = DirectoryName.register(field, canonical)
        return JsonResponse({"name": entry.name}, status=201 if created else 200)

    term = " ".join(request.GET.get("q", "").split())
    # Only explicitly shared names and events the caller can see are searchable.
    events = Event.visible(request.user).filter(removed=False).exclude(**{field: ""})
    if field in ("artist","organizer"):
        events = events.exclude(**{field+"__contains": "、"})
    shared = directory.filter(Q(normalized__contains=term.casefold()) | Q(aliases__icontains=term)).values_list("name", flat=True)
    matches = events.filter(**{field + "__icontains": term}).values_list(field, flat=True)
    values = shared.union(matches).order_by("name")
    page = Paginator(values, PAGE_SIZE).get_page(request.GET.get("page", 1))
    exact = bool(term) and (directory.filter(normalized=term.casefold()).exists() or
                            events.filter(**{field + "__iexact": term}).exists())
    names = list(page)
    portraits = {}
    if field == "artist":
        portraits = dict(directory.filter(name__in=names).exclude(portrait="").values_list("name", "portrait"))
    return JsonResponse({"names": names, "portraits": portraits, "page": page.number, "pages": page.paginator.num_pages,
                         "total": page.paginator.count, "exact": exact})


@never_cache
@require_GET
def poster(request, pk, seat=False):
    if request.user.is_authenticated:
        event = get_object_or_404(Event.visible(request.user), pk=pk)
    else:
        event = get_object_or_404(Event.objects.filter(is_public=True, removed=False), pk=pk)
    if request.GET.get("art") == "ticket":
        key, on_r2 = event.ticket_art_key, event.ticket_art_on_r2
    elif seat:
        key, on_r2 = event.seat_key, event.seat_on_r2
    else:
        key, on_r2 = event.poster_key, event.poster_on_r2
        if request.user.is_authenticated and request.GET.get("art") != "cover":
            personal = Plan.objects.filter(owner=request.user, event=event).values_list(
                "poster_key", "poster_on_r2"
            ).first()
            if personal and personal[0]:
                key, on_r2 = personal
    if not key or (on_r2 and not settings.R2_ENABLED):
        raise Http404
    if on_r2:
        response = redirect(storages["user_uploads"].url(key))
        response["Vary"] = "Cookie"
        return response
    try:
        response = FileResponse(storages["local_uploads"].open(key), content_type="image/jpeg")
        response["Vary"] = "Cookie"
        return response
    except FileNotFoundError:
        raise Http404


class EventWrite:
    model = Event
    form_class = EventForm
    template_name = "tixtar/event_form.html"

    def form_valid(self, form):
        event = form.instance
        if not event.pk:
            event.owner = self.request.user
        duplicate = Event.visible(self.request.user).exclude(pk=event.pk).filter(
            title__iexact=event.title, event_date=event.event_date, venue__iexact=event.venue)
        if duplicate.exists() and not self.request.POST.get("confirm_duplicate"):
            form.add_error(None,"已有相同名稱、時間和場地的活動，請確認是否為不同場次。")
            form.duplicate = duplicate.first()
            return self.form_invalid(form)
        uploaded = []
        seating = form.cleaned_data.get("seating")
        if seating:
            event.seat_on_r2 = settings.R2_ENABLED
            try:
                event.seat_key = storages["user_uploads" if event.seat_on_r2 else "local_uploads"].save(
                    f"seating/{uuid4().hex}.jpg", seating)
                uploaded.append((event.seat_key, event.seat_on_r2))
            except (BotoCoreError, ClientError, OSError):
                form.add_error("seating","座位圖儲存失敗，請重新選擇。")
                return self.form_invalid(form)
        for field in ("poster", "ticket_art"):
            image = form.cleaned_data.get(field)
            if not image:
                continue
            storage = storages["user_uploads" if settings.R2_ENABLED else "local_uploads"]
            try:
                key = storage.save(f"posters/{uuid4().hex}.jpg", image)
                setattr(event, field + "_key", key)
                setattr(event, field + "_on_r2", settings.R2_ENABLED)
                uploaded.append((key, settings.R2_ENABLED))
            except (BotoCoreError, ClientError, OSError):
                for key, on_r2 in uploaded:
                    delete_stored_file(key, on_r2)
                form.add_error(field, "海報儲存失敗，請重新選擇圖片或稍後再試。")
                return self.form_invalid(form)
        try:
            with transaction.atomic():
                response = super().form_valid(form)
                discovery.link_people(self.object)
                for group in form.cleaned_data.get("target_list", ()):
                    group.events.add(self.object)
                return response
        except Exception:
            for key, on_r2 in uploaded:
                delete_stored_file(key, on_r2)
            raise


class EventUpdateView(OwnedListMixin, EventWrite, UpdateView):
    def form_valid(self, form):
        if self.request.POST.get("publish") == "1":
            form.cleaned_data["is_private"] = False
            form.instance.removed = False
        return super().form_valid(form)

    def get_success_url(self):
        return reverse_lazy("tixtar:detail",args=[self.object.pk])


@login_required
@require_http_methods(["POST"])
def delete_event(request, pk):
    from django.contrib import messages

    event = get_object_or_404(Event, pk=pk, owner=request.user)
    title = event.title
    event.delete()
    messages.success(request, f"已刪除活動「{title}」。")
    return redirect(reverse("tixtar:list-list") + "#mine")


class EventCreateView(LoginRequiredMixin, EventWrite, CreateView):
    form_class = EventCreateForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        data = kwargs.get("data")
        # Older open forms submit one blank value when the list is cleared.
        if data is not None and data.getlist("target_list") == [""]:
            kwargs["data"] = data.copy()
            del kwargs["data"]["target_list"]
        return kwargs

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        owned = EventList.objects.filter(owner=self.request.user)
        form.fields["target_list"].queryset = owned
        origin = self.request.GET.get("list", "")
        if not form.is_bound and origin.isdecimal() and len(origin) < 19:
            form.initial["target_list"] = owned.filter(pk=int(origin))
        return form

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        form = context["form"]
        context["selected_lists"] = (form.cleaned_data.get("target_list") if form.is_bound
                             else form.initial.get("target_list"))
        return context

    def get_success_url(self):
        next_url = self.request.POST.get('next') or self.request.GET.get('next')
        home = str(reverse_lazy("tixtar:list-list"))
        if next_url and next_url.startswith("/") and not next_url.startswith("//"):
            try:
                route = resolve(next_url)
            except Resolver404:
                route = None
            if route and route.view_name in ("tixtar:global-record-create", "tixtar:record-create", "tixtar:journal"):
                return reverse(route.view_name, kwargs=route.kwargs, query={"event_id": self.object.pk})
        if next_url and next_url != home and url_has_allowed_host_and_scheme(next_url, {self.request.get_host()}):
            return next_url
        return home + "#mine"


class SupportGroupCreateView(LoginRequiredMixin, CreateView):
    model = SupportGroup
    fields = ['group_id', 'display_name']

    def form_valid(self, form):
        if self.request.POST.get("inline"):
            self.object = form.save()
            return JsonResponse({"id": self.object.pk, "name": self.object.display_name}, status=201)
        return super().form_valid(form)

    def form_invalid(self, form):
        if self.request.POST.get("inline"):
            return JsonResponse({"error": " ".join([
                str(message) for errors in form.errors.values() for message in errors
            ])}, status=400)
        return super().form_invalid(form)

    template_name = 'tixtar/support_group_form.html'

    def get_success_url(self):
        next_url = self.request.POST.get('next') or self.request.GET.get('next')
        if next_url and url_has_allowed_host_and_scheme(next_url, {self.request.get_host()}):
            return next_url
        return reverse_lazy('tixtar:list-list')


@login_required
@require_http_methods(["POST"])
def delete_list(request, pk):
    from django.contrib import messages
    event_list = get_object_or_404(EventList, pk=pk, owner=request.user)
    name = event_list.name
    event_list.delete()
    if event_list.cover_key:
        transaction.on_commit(lambda: delete_stored_file(event_list.cover_key, event_list.cover_on_r2))
    messages.success(request, f"已刪除清單「{name}」。")
    return redirect("tixtar:list-list")


class RecordBase(LoginRequiredMixin, VisibleEventChoices, CreateView):
    model = EventRecord
    form_class = EventRecordForm
    template_name = 'tixtar/event_record_form.html'
    success_url = reverse_lazy('tixtar:list-list')

    def get_initial(self):
        initial = super().get_initial()
        event_id = self.request.GET.get('event_id')
        if event_id:
            try:
                event = Event.visible(self.request.user).get(pk=event_id, removed=False)
                initial['event'] = event
                initial['event_title'] = event.title
                initial['venue'] = event.venue
                if event.event_date:
                    initial['date'] = timezone.localdate(event.event_date)
            except (ValueError, OverflowError, Event.DoesNotExist):
                pass
        return initial


    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        field = form.fields["event"]
        field.queryset = field.queryset.filter(removed=False)
        field.required = True
        field.label = "演出活動"
        field.error_messages["required"] = "請搜尋並選擇活動。找不到時，請先新增演出活動。"
        form.fields["event_title"].required = False
        return form

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        form = context["form"]
        context["selected_event"] = form.cleaned_data.get("event") if form.is_bound else form.initial.get("event")
        return context

    def form_valid(self, form):
        selected = form.cleaned_data.get("event")
        if selected:
            form.instance.event_title = selected.title
            form.instance.venue = form.instance.venue or selected.venue
        photo = form.cleaned_data.get("photo")
        if photo:
            try:
                key = save_photo(photo)
            except (BotoCoreError, ClientError, OSError):
                form.add_error("photo", "照片儲存失敗，請重新選擇後再試。")
                return self.form_invalid(form)
        with transaction.atomic():
            if not hasattr(self, "event_list"):
                # Serialize first use per member, including when no list exists yet.
                owner = self.request.user
                get_user_model().objects.select_for_update().get(pk=owner.pk)
                self.event_list = EventList.objects.filter(owner=owner, name="我的參加紀錄").order_by("pk").first()
                if not self.event_list:
                    self.event_list = EventList.objects.create(
                        owner=self.request.user, code=uuid4().hex, name="我的參加紀錄")
            if selected:
                self.event_list.events.add(selected)
            form.instance.event_list = self.event_list
            response = super().form_valid(form)
            if photo:
                ShowPhoto.objects.create(owner=self.request.user, record=self.object,
                                         image_key=key, image_on_r2=settings.R2_ENABLED)
            return response


class GlobalEventRecordCreateView(RecordBase):
    def get_success_url(self):
        record = self.object
        entries = hub.records(self.request.user)
        focus = record.pk
        if record.event_id:
            focus = entries.filter(event_id=record.event_id, date=record.date).order_by("pk").first().pk
        upcoming = entries.filter(hub.upcoming_record(self.request.user), pk=focus).exists()
        return reverse("tixtar:list-list", query={
            "wallet_mode": "upcoming" if upcoming else "attended", "wallet_id": focus,
        }, fragment="wallet")


class EventRecordCreateView(RecordBase):
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            self.event_list = get_object_or_404(EventList, pk=kwargs["list_pk"], owner=request.user)
        return super().dispatch(request, *args, **kwargs)

    def get_success_url(self):
        return reverse_lazy('tixtar:list-detail', kwargs={'pk': self.kwargs['list_pk']})



def attach_wallet_posters(user, page):
    # Resolve only the current page. Hidden events must not expose their poster.
    ids = {row["code"] for row in page if row["code"]}
    visible = {pk: poster or ticket for pk, poster, ticket in
               Event.visible(user).filter(pk__in=ids).values_list("pk", "poster_key", "ticket_art_key")}
    custom = {item.event_id: item for item in Plan.objects.filter(owner=user, event_id__in=visible.keys())}
    manual = hub.records(user).in_bulk([row["ref"] for row in page if row["source"] == "record"])
    for row in page:
        event_id = row["code"]
        if event_id in visible:
            kind, pk = "event", event_id
            target = custom.get(pk)
            row["custom"] = bool(target and target.poster_key)
            row["has_poster"] = row["custom"] or bool(visible[pk])
        else:
            if row["source"] != "record":
                continue
            kind, pk = "record", row["ref"]
            target = manual.get(pk)
            row["custom"] = row["has_poster"] = bool(target and target.poster_key)
        row["crop"] = target.poster_crop if target else {}
        row["poster_url"] = reverse("tixtar:wallet-poster", args=[kind, pk])


@never_cache
@require_http_methods(["GET", "POST"])
def wallet_poster(request, kind, pk):
    if not request.user.is_authenticated:
        return JsonResponse({"error":"login_required"}, status=401)
    event = record = None
    if kind == "record":
        record = get_object_or_404(hub.records(request.user), pk=pk)
        if record.event_id and Event.visible(request.user).filter(pk=record.event_id).exists():
            raise Http404
    elif kind == "event":
        event = get_object_or_404(Event.visible(request.user), pk=pk)
    else:
        raise Http404
    if request.method == "POST":
        error = hub.update_poster(request, event=event, record=record)
        if error:
            return JsonResponse({"error":error}, status=400)
        return JsonResponse({"ok":True})
    source = record
    if event:
        source = Plan.objects.filter(owner=request.user, event=event).exclude(poster_key="").first() or event
    if event and source is event and event.ticket_art_key:
        key, remote = event.ticket_art_key, event.ticket_art_on_r2
    else:
        key, remote = source.poster_key, source.poster_on_r2
    if not key or (remote and not settings.R2_ENABLED):
        raise Http404
    storage = storages["user_uploads" if remote else "local_uploads"]
    try:
        return FileResponse(storage.open(key, "rb"), content_type="image/jpeg")
    except (FileNotFoundError, ClientError):
        raise Http404


@never_cache
@require_http_methods(["POST"])
def wallet_visibility(request, source, pk):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "login_required"}, status=401)
    action = request.POST.get("action")
    if action not in ("remove", "restore"):
        return JsonResponse({"error": "invalid_action"}, status=400)
    if source not in ("show", "record"):
        raise Http404
    hub.set_personal_visibility(request.user, source, pk, hidden=action == "remove")
    return JsonResponse({"ok": True})
