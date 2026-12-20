from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from .ticket_models import TicketConversation, TicketListing


class ListingForm(forms.ModelForm):
    class Meta:
        model = TicketListing
        fields = [
            "kind", "title", "show_date", "quantity", "area", "face_price",
            "platform", "handoff", "adjacent", "named_ticket", "wanted", "notes",
        ]
        widgets = {
            "show_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "notes": forms.Textarea(attrs={"rows": 4}),
        }
        help_texts = {
            "face_price": "填寫票面所列的每張原價，請勿加收費用或搭售。",
            "wanted": "若刊登換票，填寫希望交換的節目、日期、票區或張數。",
        }

    def clean_show_date(self):
        value = self.cleaned_data["show_date"]
        if value < timezone.localdate():
            raise forms.ValidationError("請選擇今天或未來的場次。")
        return value

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("kind") == TicketListing.Kind.EXCHANGE:
            if not cleaned.get("wanted"):
                self.add_error("wanted", "請填寫希望換到的票券條件。")
        else:
            cleaned["wanted"] = ""
        return cleaned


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
    return render(request, "tixtar/tickets/board.html")


@never_cache
@require_GET
def listings(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "login_required"}, status=401)
    keyword = request.GET.get("q", "").strip()[:160]
    kind = request.GET.get("kind")
    status = request.GET.get("status", "open")
    items = TicketListing.objects.select_related("owner").order_by("-created_at", "-pk")
    if status != "all":
        items = items.filter(closed_at__isnull=status != "closed")
    if kind in TicketListing.Kind.values:
        items = items.filter(kind=kind)
    if keyword:
        items = items.filter(
            Q(title__icontains=keyword) | Q(area__icontains=keyword) | Q(platform__icontains=keyword)
        )
    return ajax_page(request, items, "tixtar/tickets/listings.html", keyword=keyword)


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
    listing = get_object_or_404(TicketListing.objects.select_related("owner"), pk=pk)
    form = DiscussionForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            locked = TicketListing.objects.select_for_update().get(pk=pk)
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
    listing = get_object_or_404(TicketListing, pk=pk)
    items = listing.comments.select_related("author").order_by("-pk")
    return ajax_page(request, items, "tixtar/tickets/discussion.html", empty="目前還沒有留言。")


@login_required
@require_POST
def close(request, pk):
    listing = get_object_or_404(TicketListing, pk=pk, owner=request.user)
    TicketListing.objects.filter(pk=pk, closed_at__isnull=True).update(closed_at=timezone.now())
    return redirect("tixtar:ticket-detail", pk=listing.pk)


@login_required
@require_POST
def contact(request, pk):
    with transaction.atomic():
        listing = get_object_or_404(
            TicketListing.objects.select_for_update().exclude(owner=request.user), pk=pk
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
