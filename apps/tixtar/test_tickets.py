from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Event
from .ticket_models import TicketConversation, TicketListing


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class TicketExchangeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = get_user_model().objects
        cls.owner = user.create_user("seller")
        cls.visitor = user.create_user("buyer")
        cls.stranger = user.create_user("unrelated")
        cls.listing = TicketListing.objects.create(
            owner=cls.owner, kind="transfer", title="五月天演唱會",
            show_date=timezone.localdate() + timedelta(days=10),
            area="紅區", quantity=2, face_price=2999, handoff="official",
        )

    def url(self, name, **kwargs):
        return reverse("tixtar:ticket-" + name, kwargs=kwargs)

    def test_page_loads_shell_and_filters_stable_pages(self):
        endpoint = self.url("listings")
        self.assertEqual(self.client.get(endpoint).status_code, 401)
        self.client.force_login(self.visitor)
        for number in range(10):
            TicketListing.objects.create(
                owner=self.owner, kind="exchange", title=f"示範節目 {number}",
                show_date=self.listing.show_date, area="藍區", quantity=1,
                face_price=1200, handoff="in_person", wanted="同場另一區",
            )
        shell = self.client.get(self.url("board"))
        self.assertContains(shell, "data-panel=\"tickets\"")
        self.assertNotContains(shell, self.listing.title)
        first = self.client.get(endpoint, {"kind": "exchange", "q": "藍區"}).json()
        second = self.client.get(endpoint, {"kind": "exchange", "q": "藍區", "page": 999}).json()
        self.assertEqual((first["total"], first["page"], first["pages"]), (10, 1, 2))
        self.assertEqual((second["total"], second["page"]), (10, 2))
        self.assertEqual(first["html"].count("<article"), 9)
        self.assertEqual(second["html"].count("<article"), 1)
        self.assertIn("找不到", self.client.get(endpoint, {"q": "沒有這場"}).json()["html"])

    def test_listing_form_creates_all_three_kinds_with_venue_and_price(self):
        self.client.force_login(self.visitor)
        page = self.client.get(self.url("create"))
        self.assertContains(page, self.url("options", field="title"))
        self.assertContains(page, self.url("options", field="venue"))
        form = {
            "title": "巡演", "venue": "台北小巨蛋", "show_date": self.listing.show_date.isoformat(),
            "area": "B 區", "quantity": 1, "face_price": 1800, "handoff": "official",
        }
        response = self.client.post(self.url("create"), {**form, "kind": "wanted", "venue": ""})
        self.assertEqual(response.status_code, 200)
        self.assertIn("venue", response.context["form"].errors)
        self.assertFalse(TicketListing.objects.filter(owner=self.visitor).exists())
        for kind in TicketListing.Kind:
            with self.subTest(kind=kind):
                response = self.client.post(self.url("create"), {**form, "kind": kind})
                self.assertEqual(response.status_code, 302)
                listing = TicketListing.objects.get(owner=self.visitor, kind=kind)
                self.assertEqual(listing.face_price, 1800)
                self.assertEqual(listing.venue, "台北小巨蛋")
                self.assertContains(self.client.get(response.url), listing.venue)
        wanted = TicketListing.objects.get(owner=self.visitor, kind="wanted")
        filtered = self.client.get(self.url("listings"), {"q": "小巨蛋", "kind": "wanted"}).json()
        self.assertEqual(filtered["total"], 1)
        self.assertIn("求票預算", filtered["html"])
        self.assertIn("官方轉票", filtered["html"])
        self.client.post(self.url("close", pk=wanted.pk))
        self.assertContains(self.client.get(self.url("detail", pk=wanted.pk)), "已徵到")

    def test_option_search_only_returns_public_events_and_distinct_paginated_names(self):
        titles = self.url("options", field="title")
        venues = self.url("options", field="venue")
        self.assertEqual(self.client.get(titles).status_code, 401)
        self.client.force_login(self.owner)
        Event.objects.create(owner=self.owner, title="隱藏節目", venue="隱藏地點", is_public=False)
        Event.objects.create(owner=self.owner, title="下架節目", venue="隱藏地點", is_public=True, removed=True)
        for number in range(10):
            Event.objects.create(
                title=f"公開節目 {number:02}", artist="範例樂團", venue="台北小巨蛋", city="台北", is_public=True
            )
        Event.objects.create(title="公開節目 00", venue="台北小巨蛋", city="台北", is_public=True)
        first = self.client.get(titles, {"q": "公開節目"}).json()
        self.assertEqual((first["total"], first["page"], first["pages"]), (10, 1, 2))
        self.assertEqual(len(first["names"]), 9)
        self.assertEqual(self.client.get(titles, {"q": "範例樂團", "page": 999}).json()["names"], ["公開節目 09"])
        self.assertEqual(self.client.get(titles, {"q": "隱藏"}).json()["names"], [])
        self.assertEqual(self.client.get(venues, {"q": "台北"}).json()["names"], ["台北小巨蛋"])
        self.assertEqual(self.client.get(venues, {"q": "隱藏"}).json()["names"], [])
        self.assertEqual(self.client.post(titles, {"name": "不可新增"}).status_code, 405)

    def test_public_messages_escape_markup_and_closed_listing_rejects_post(self):
        page = self.url("detail", pk=self.listing.pk)
        comments = self.url("comments", pk=self.listing.pk)
        close = self.url("close", pk=self.listing.pk)
        self.client.force_login(self.visitor)
        self.client.post(page, {"body": "<script>alert(1)</script>"})
        self.assertIn("&lt;script&gt;", self.client.get(comments).json()["html"])
        self.assertEqual(self.client.post(close).status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(close).status_code, 405)
        self.assertEqual(self.client.post(close).status_code, 302)
        self.assertContains(self.client.get(page), "已售出")
        self.assertEqual(self.client.get(self.url("listings")).json()["total"], 0)
        self.assertEqual(self.client.get(self.url("listings"), {"status": "closed"}).json()["total"], 1)
        self.assertContains(self.client.post(page, {"body": "late"}), "這則刊登已結束")
        self.assertEqual(self.client.get(comments).json()["total"], 1)

    def test_conversation_visible_only_to_participants_and_reused(self):
        self.client.force_login(self.visitor)
        start = self.url("contact", pk=self.listing.pk)
        first = self.client.post(start)
        self.assertEqual(self.client.post(start).url, first.url)
        thread = TicketConversation.objects.get()
        content = self.url("messages", pk=thread.pk)
        self.assertEqual(self.client.post(first.url, {"body": "想確認官方轉票方式"}).status_code, 302)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.url("inbox-page")).json()["total"], 1)
        self.assertIn("想確認官方轉票方式", self.client.get(content).json()["html"])
        self.assertEqual(self.client.post(first.url, {"body": "可以官方轉票"}).status_code, 302)
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.url("inbox-page")).json()["total"], 0)
        self.assertEqual(self.client.get(content).status_code, 404)
        self.assertEqual(self.client.post(first.url, {"body": "unauthorized"}).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(content).status_code, 401)

    def test_delete_listing_only_by_owner_and_preserves_private_history(self):
        pk = self.listing.pk
        delete = self.url("delete", pk=pk)
        self.client.force_login(self.visitor)
        thread = self.client.post(self.url("contact", pk=pk)).url
        self.client.post(thread, {"body": "保留對話紀錄"})
        self.assertEqual(self.client.post(delete).status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(delete).status_code, 405)
        self.assertEqual(self.client.post(delete).status_code, 302)
        self.assertEqual(self.client.get(self.url("listings"), {"status": "all"}).json()["total"], 0)
        self.assertEqual(self.client.get(self.url("detail", pk=pk)).status_code, 404)
        self.assertEqual(self.client.get(self.url("comments", pk=pk)).status_code, 404)
        self.client.force_login(self.visitor)
        self.assertContains(self.client.get(thread), "已刪除刊登")
        messages = self.url("messages", pk=TicketConversation.objects.get().pk)
        self.assertIn("保留對話紀錄", self.client.get(messages).json()["html"])
        self.assertEqual(self.client.post(self.url("contact", pk=pk)).status_code, 404)
        self.assertContains(self.client.post(thread, {"body": "晚到的留言"}), "這則刊登已結束")
