from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Coalesce
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from .models import Event
from .ticket_models import TicketConversation, TicketListing


class ListingForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["venue"].required = True
        for field in ("title", "venue"):
            self.fields[field].widget.attrs.update({
                "placeholder": "點擊查看已有名稱，或輸入關鍵字",
                "aria-controls": f"picker-{field}",
                "aria-expanded": "false",
            })

    class Meta:
        model = TicketListing
        fields = ["kind", "title", "venue", "show_date", "area", "quantity", "face_price", "handoff"]
        widgets = {
            "show_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }
        help_texts = {
            "face_price": "讓票與換票請填每張票面原價。求票請填可接受的每張預算。",
        }

    def clean_show_date(self):
        value = self.cleaned_data["show_date"]
        if value < timezone.localdate():
            raise forms.ValidationError("請選擇今天或未來的場次。")
        return value


class DiscussionForm(forms.Form):
    body = forms.CharField(
        label="內容", max_length=800,
        widget=forms.Textarea(attrs={"rows": 3, "maxlength": 800}),
    )


def ajax_page(request, items, template, **context):
    page = Paginator(items, 9).get_page(request.GET.get("page", "1"))
    html = render_to_string(template, {"page": page, **context}, request=request)
    return JsonResponse({
        "html": html, "page": page.number, "pages": page.paginator.num_pages,
        "total": page.paginator.count,
    })


def member_threads(user):
    return TicketConversation.objects.filter(
        Q(listing__owner=user) | Q(interested_member=user)
    ).select_related("listing", "listing__owner", "interested_member")


@login_required
@never_cache
@require_GET
def board(request):
    return render(request, "tixtar/tickets/board.html", {"ticket_kinds": TicketListing.Kind.choices})


@never_cache
@require_GET
def listings(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "login_required"}, status=401)
    keyword = request.GET.get("q", "").strip()[:200]
    kind = request.GET.get("kind")
    status = request.GET.get("status", "open")
    items = TicketListing.objects.filter(deleted_at=None).select_related("owner").order_by("-created_at", "-pk")
    if status != "all":
        items = items.filter(closed_at__isnull=status != "closed")
    if kind in TicketListing.Kind.values:
        items = items.filter(kind=kind)
    if keyword:
        items = items.filter(
            Q(title__icontains=keyword) | Q(venue__icontains=keyword) |
            Q(area__icontains=keyword) | Q(platform__icontains=keyword)
        )
    return ajax_page(request, items, "tixtar/tickets/listings.html", keyword=keyword)


@never_cache
@require_GET
def listing_options(request, field):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "login_required"}, status=401)
    if field not in ("title", "venue"):
        raise Http404
    keyword = request.GET.get("q", "").strip()[:200]
    events = Event.objects.filter(is_public=True, removed=False).exclude(**{field: ""})
    match = Q(**{f"{field}__icontains": keyword})
    if field == "title":
        match |= Q(artist__icontains=keyword) | Q(venue__icontains=keyword)
    else:
        match |= Q(city__icontains=keyword) | Q(country__icontains=keyword)
    names = events.filter(match).order_by(field).values_list(field, flat=True).distinct()
    page = Paginator(names, 9).get_page(request.GET.get("page", "1"))
    return JsonResponse({
        "names": list(page), "page": page.number, "pages": page.paginator.num_pages,
        "total": page.paginator.count,
    })


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def create(request):
    form = ListingForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        item = form.save(commit=False)
        item.owner = request.user
        item.save()
        return redirect("tixtar:ticket-detail", pk=item.pk)
    return render(request, "tixtar/tickets/form.html", {"form": form})


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def detail(request, pk):
    listing = get_object_or_404(TicketListing.objects.select_related("owner"), pk=pk, deleted_at=None)
    form = DiscussionForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            locked = get_object_or_404(TicketListing.objects.select_for_update(), pk=pk, deleted_at=None)
            if locked.closed_at:
                form.add_error(None, "這則刊登已結束。")
            else:
                locked.comments.create(author=request.user, body=form.cleaned_data["body"])
                return redirect("tixtar:ticket-detail", pk=pk)
    return render(request, "tixtar/tickets/detail.html", {"listing": listing, "form": form})


@never_cache
@require_GET
def comments(request, pk):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "login_required"}, status=401)
    listing = get_object_or_404(TicketListing, pk=pk, deleted_at=None)
    items = listing.comments.select_related("author").order_by("-pk")
    return ajax_page(request, items, "tixtar/tickets/discussion.html", empty="目前還沒有留言。")


@login_required
@require_POST
def close(request, pk):
    listing = get_object_or_404(TicketListing, pk=pk, owner=request.user, deleted_at=None)
    TicketListing.objects.filter(pk=pk, closed_at__isnull=True).update(closed_at=timezone.now())
    return redirect("tixtar:ticket-detail", pk=listing.pk)


@login_required
@require_POST
def delete(request, pk):
    from django.contrib import messages as flash

    now = timezone.now()
    if not TicketListing.objects.filter(pk=pk, owner=request.user, deleted_at=None).update(
        deleted_at=now, closed_at=Coalesce("closed_at", now)
    ):
        raise Http404
    flash.success(request, "已刪除刊登。原有私訊仍可在「我的對話」查看。")
    return redirect("tixtar:ticket-board")


@login_required
@require_POST
def contact(request, pk):
    with transaction.atomic():
        listing = get_object_or_404(
            TicketListing.objects.select_for_update().exclude(owner=request.user), pk=pk, deleted_at=None
        )
        thread = listing.conversations.filter(interested_member=request.user).first()
        if not thread:
            if listing.closed_at:
                return redirect("tixtar:ticket-detail", pk=pk)
            thread, _ = listing.conversations.get_or_create(interested_member=request.user)
    return redirect("tixtar:ticket-thread", pk=thread.pk)


@login_required
@never_cache
@require_GET
def inbox(request):
    return render(request, "tixtar/tickets/inbox.html")


@never_cache
@require_GET
def inbox_page(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "login_required"}, status=401)
    threads = member_threads(request.user).order_by("-updated_at", "-pk")
    return ajax_page(request, threads, "tixtar/tickets/inbox_list.html")


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def conversation(request, pk):
    thread = get_object_or_404(member_threads(request.user), pk=pk)
    form = DiscussionForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            listing = TicketListing.objects.select_for_update().get(pk=thread.listing_id)
            if listing.closed_at:
                form.add_error(None, "這則刊登已結束，對話仍可查看。")
            else:
                thread.messages.create(author=request.user, body=form.cleaned_data["body"])
                thread.save(update_fields=["updated_at"])
                return redirect("tixtar:ticket-thread", pk=pk)
    return render(request, "tixtar/tickets/thread.html", {"thread": thread, "form": form})


@never_cache
@require_GET
def messages(request, pk):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "login_required"}, status=401)
    thread = get_object_or_404(member_threads(request.user), pk=pk)
    items = thread.messages.select_related("author").order_by("-pk")
    return ajax_page(request, items, "tixtar/tickets/discussion.html", empty="還沒有訊息。")
