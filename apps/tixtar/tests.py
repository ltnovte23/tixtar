from django.contrib.auth import get_user_model
from unittest.mock import patch

from django.conf import settings
from django.test import TestCase, override_settings
from redis.exceptions import ConnectionError as RedisConnectionError
from django.urls import reverse
from django.utils import timezone

from .models import Event, EventList


@override_settings(CACHES={
    **settings.CACHES,
    "overview": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "test-overview",
    },
})
class OverviewTests(TestCase):
    def test_new_portrait_credit_is_visible_without_a_restart(self):
        from .photos import photo_credit_for
        with patch("apps.tixtar.photos.CATALOG_PATH") as catalog:
            catalog.stat.return_value.st_mtime_ns = 1
            catalog.read_text.return_value = "{}"
            self.assertIsNone(photo_credit_for("photo"))
            catalog.stat.return_value.st_mtime_ns = 2
            catalog.read_text.return_value = '{"photo":{"author":"Artist"}}'
            self.assertEqual(photo_credit_for("photo")["author"], "Artist")

    def setUp(self):
        from django.core.cache import caches
        caches["overview"].clear()
        self.user = get_user_model().objects.create_user(username="viewer")
        self.client.force_login(self.user)
        self.lists = reverse("tixtar:lists-page")
        self.events = reverse("tixtar:events-page")

    def test_cached_pages_and_committed_changes(self):
        query = {"q": "tour"}
        self.assertEqual(self.client.get(self.lists, query).json()["total"], 0)
        with patch("apps.tixtar.views.render_to_string") as render:
            self.assertEqual(self.client.get(self.lists, query).json()["total"], 0)
            render.assert_not_called()
        with self.captureOnCommitCallbacks(execute=True):
            item = EventList.objects.create(owner=self.user, name="tour", code="A")
        self.assertEqual(self.client.get(self.lists, query).json()["total"], 1)
        with self.captureOnCommitCallbacks(execute=True):
            item.name = "festival"
            item.save()
        self.assertEqual(self.client.get(self.lists, query).json()["total"], 0)
        self.assertEqual(self.client.get(self.lists).json()["total"], 1)
        with self.captureOnCommitCallbacks(execute=True):
            item.delete()
        self.assertEqual(self.client.get(self.lists).json()["total"], 0)

    def test_separate_users_and_owner_changes(self):
        other = get_user_model().objects.create_user(username="other")
        item = EventList.objects.create(owner=self.user, name="tour", code="A")
        self.assertEqual(self.client.get(self.lists).json()["total"], 1)
        self.client.force_login(other)
        self.assertEqual(self.client.get(self.lists).json()["total"], 0)
        for name in ("list-detail", "list-edit", "record-create"):
            url = reverse("tixtar:" + name, args=[item.pk])
            self.assertEqual(self.client.get(url).status_code, 404)
        with self.captureOnCommitCallbacks(execute=True):
            item.owner = other
            item.save()
        self.assertEqual(self.client.get(self.lists).json()["total"], 1)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.lists).json()["total"], 0)

    def test_cache_failure_still_serves_data(self):
        with patch("apps.tixtar.overview_cache.caches") as caches:
            caches.__getitem__.side_effect = RedisConnectionError()
            with self.assertLogs("apps.tixtar.overview_cache", level="WARNING"):
                self.assertEqual(self.client.get(self.events).json()["total"], 0)

    def test_shell_and_private_pages(self):
        other = get_user_model().objects.create_user(username="other")
        EventList.objects.create(owner=other, name="private", code="secret")
        for i in range(11):
            EventList.objects.create(owner=self.user, name=f"item-{i}", code=str(i))
        shell = self.client.get(reverse("tixtar:list-list"))
        self.assertNotContains(shell, "item-")
        self.assertContains(shell, f'data-url="{self.lists}"')
        explore = self.client.get(reverse("tixtar:explore"))
        public_events = reverse("tixtar:public-events")
        for period in ("upcoming", "past", "undated"):
            self.assertContains(explore, f'data-url="{public_events}?period={period}"')
        first = self.client.get(self.lists).json()
        self.assertEqual((first["total"], first["pages"]), (11, 2))
        self.assertEqual(first["html"].count("<article "), 9)
        self.assertNotIn("private", first["html"])
        last = self.client.get(self.lists, {"page": 99}).json()
        self.assertEqual(last["page"], 2)
        self.assertIn("item-0", last["html"])
        self.assertNotIn("item-0", first["html"])
        self.assertEqual(self.client.get(self.lists, {"q": "item-10"}).json()["total"], 1)
        empty = self.client.get(self.lists, {"q": "<script>"}).json()
        self.assertIn("找不到", empty["html"])
        self.assertNotIn("<script>", empty["html"])

    def test_event_pages_and_expired_login(self):
        self.assertEqual(self.client.get(self.events).json()["total"], 0)
        date = timezone.now()
        with self.captureOnCommitCallbacks(execute=True):
            for i in range(11):
                Event.objects.create(title=f"show-{i}", event_date=date)
        self.assertEqual(self.client.get(self.events).json()["total"], 11)
        # Upcoming period is also cached cleanly.
        self.assertEqual(self.client.get(self.events, {"period": "upcoming"}).json()["total"], 11)
        with patch("apps.tixtar.views.render_to_string") as render:
            self.assertEqual(self.client.get(self.events, {"period": "upcoming"}).json()["total"], 11)
            render.assert_not_called()
        page = self.client.get(self.events, {"page": 2}).json()
        self.assertIn("show-9", page["html"])
        self.assertEqual(page["html"].count('class="show-tile"'), 2)
        self.assertIn("show-10", page["html"])
        self.assertNotIn("show-0", page["html"])
        self.client.logout()
        for url in (self.events, self.lists):
            self.assertEqual(self.client.get(url).status_code, 401)

    def test_create_from_attendance_form(self):
        create = reverse("tixtar:event-create")
        record = reverse("tixtar:global-record-create")
        response = self.client.get(create, {"next": record})
        self.assertContains(response, "datetime-picker", count=4)
        from django.templatetags.static import static
        self.assertContains(response, static("tixtar/css/forms.css"))
        response = self.client.post(create, {
            "title": "夜場", "event_date": "2027-05-01 00:30", "venue": "小劇場", "next": record,
        })
        event = Event.objects.get()
        self.assertEqual(response.url, f"{record}?event_id={event.pk}")
        initial = self.client.get(response.url).context["form"].initial
        self.assertEqual(initial["event"], event)
        self.assertEqual(initial["event_title"], "夜場")
        self.assertEqual(initial["venue"], "小劇場")
        self.assertEqual(str(initial["date"]), "2027-05-01")

    def test_create_minimal_and_privacy(self):
        create = reverse("tixtar:event-create")
        form = self.client.get(create).context["form"]
        self.assertEqual([k for k,v in form.fields.items() if v.required], ["title"])
        self.assertFalse(form["is_private"].value())
        self.assertEqual(self.client.post(create, {"title": "  "}).status_code, 200)
        self.assertEqual(self.client.post(create, {"title": "SecretShow", "is_private": "on"}).status_code, 302)
        event = Event.objects.get()
        self.assertEqual(event.owner, self.user)
        self.assertFalse(event.is_public)
        mine = reverse("tixtar:mine-page")
        self.assertIn("SecretShow", self.client.get(mine).json()["html"])
        self.assertEqual(self.client.get(self.events).json()["total"], 0)
        self.client.force_login(get_user_model().objects.create_user("other"))
        self.assertEqual(self.client.get(mine).json()["total"], 0)
        self.assertNotContains(self.client.get(reverse("tixtar:global-record-create"), {"event_id": event.pk}), "SecretShow")
        create_list = reverse("tixtar:list-create")
        self.assertNotContains(self.client.get(create_list), "SecretShow")
        self.client.post(create_list, {"name":"test", "code":"test", "events":[event.pk]})
        self.assertFalse(EventList.objects.exists())

    def test_grouped_explore_and_shortcuts(self):
        html = self.client.get(reverse("tixtar:list-list")).content.decode()
        nav = html.split('aria-label="行程快捷操作"')[1].split("</nav>")[0]
        positions = [nav.index(label) for label in (
            "探索活動", "新增演出活動", "新增參加紀錄", "建立新活動清單", "新增活動群組", "私人圖片與CSV匯出")]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn(f'{reverse("tixtar:public-events")}?period=', html)
        html = self.client.get(reverse("tixtar:explore")).content.decode()
        self.assertNotIn('name="period"', html)
        for period in ("upcoming", "past", "undated"):
            self.assertIn(f'{reverse("tixtar:public-events")}?period={period}', html)
        Event.objects.create(title="TBA")
        Event.objects.create(title="hidden", owner=self.user, is_public=False)
        Event.objects.create(title="dated", event_date=timezone.now())
        data = self.client.get(self.events, {"period":"undated"}).json()
        self.assertEqual(data["total"], 1)
        self.assertIn("TBA", data["html"])

    def test_discovery(self):
        create = reverse("tixtar:event-create")
        data = {"title":"Live", "artist":"Star", "organizer":"City", "category":"演唱會",
                "event_date":"2027-01-02T19:00", "end_date":"2027-01-02T18:00"}
        self.assertIn("end_date", self.client.post(create, data).context["form"].errors)
        data["end_date"] = "2027-01-02T21:00"
        self.assertEqual(self.client.post(create, data).status_code, 302)
        self.client.force_login(get_user_model().objects.create_user("fan"))
        html = self.client.get(self.events, {"q":"City"}).json()["html"]
        for text in ("Live", "Star", "City", "演唱會", "21:00"):
            self.assertIn(text, html)
        self.assertIn("找不到", self.client.get(self.events, {"q":"missing"}).json()["html"])

    def test_shared_names_and_public_default(self):
        create = reverse("tixtar:event-create")
        url = reverse("tixtar:names", args=["artist"])
        for name in ("", "  ", "a" * 1001):
            self.assertEqual(self.client.post(url, {"name":name}).status_code, 400)
        self.assertEqual(self.client.post(url, {"name":" Star  Band "}).status_code, 201)
        self.assertEqual(self.client.post(url, {"name":"star band"}).status_code, 200)
        self.assertFalse(Event.objects.exists())
        self.client.post(create, {"title":"Only title"})
        self.assertTrue(Event.objects.get().is_public)
        self.client.force_login(get_user_model().objects.create_user("fan"))
        self.assertEqual(self.client.get(url).json()["names"], ["Star Band"])
        self.assertFalse(self.client.get(url, {"q":"star"}).json()["exact"])
        self.assertTrue(self.client.get(url, {"q":"STAR BAND"}).json()["exact"])
        org = reverse("tixtar:names", args=["organizer"])
        self.assertEqual(self.client.get(org).json()["total"], 0)
        self.assertEqual(self.client.post(org, {"name":"Star Band"}).status_code, 201)
        self.client.logout()
        self.assertEqual(self.client.post(url, {"name":"bad"}).status_code, 401)

    def test_artist_avatars_follow_results(self):
        from .models import DirectoryName
        for n in range(10):
            person, _ = DirectoryName.register("artist", f"Tour{n}")
            person.portrait = f"/tixtar/portraits/photo{n}/"
            person.save(update_fields=["portrait"])
        DirectoryName.register("artist", "NoPhoto")
        url = reverse("tixtar:names", args=["artist"])
        data = self.client.get(url, {"q": "Tour", "page": 2}).json()
        self.assertEqual(data["portraits"], {"Tour9": person.portrait})
        self.assertEqual(self.client.get(url, {"q":"NoPhoto"}).json()["portraits"], {})
        html = self.client.get(reverse("tixtar:people"), {"q":"Tour9"}).json()["html"]
        self.assertIn('class="artist-avatar"', html)
        self.assertIn(person.portrait, html)
        self.assertNotIn("photo0/", html)
        self.assertContains(self.client.get(reverse("tixtar:profile", args=[person.pk])), "artist-profile")

    def test_names(self):
        create = self.client.get(reverse("tixtar:event-create"))
        self.assertNotContains(create, "data-open")
        self.assertNotContains(create, 'type="search"')
        self.assertContains(create, 'placeholder="點選查看已有名稱，或輸入關鍵字"', count=2)
        for field in ("artist", "organizer"):
            self.assertContains(create, reverse("tixtar:names", args=[field]))
            self.assertContains(create, f'aria-controls="picker-{field}"')
        for i in range(10):
            Event.objects.create(title="show", artist=f"artist{i}", organizer="team")
        Event.objects.create(owner=self.user, is_public=False, title="hide", artist="hidden", organizer="hidden")
        url = reverse("tixtar:names", args=["artist"])
        self.assertEqual(self.client.get(url, {"q":"hidden"}).json()["names"], ["hidden"])
        self.client.force_login(get_user_model().objects.create_user("other"))
        self.assertEqual(self.client.get(url, {"q":"IST3"}).json()["names"], ["artist3"])
        self.assertEqual(self.client.get(url, {"q":"hidden"}).json()["names"], [])
        self.assertEqual(self.client.get(url, {"page":99}).json()["names"], ["artist9"])
        self.assertEqual(self.client.get(reverse("tixtar:names", args=["organizer"])).json()["names"], ["team"])
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 401)

    @override_settings(R2_ENABLED=False)
    def test_poster(self):
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.core.files.storage import InMemoryStorage
        url = reverse("tixtar:event-create")
        invalid = self.client.post(url, {"title":"show", "poster":SimpleUploadedFile("a.png", b"bad")})
        self.assertIn("poster", invalid.context["form"].errors)
        buf = BytesIO()
        Image.new("RGB", (30, 40)).save(buf, "PNG")
        with patch("apps.tixtar.views.storages", {"local_uploads":InMemoryStorage()}):
            self.assertEqual(self.client.post(url, {"title":"show","is_private":"on","poster":SimpleUploadedFile("a.png", buf.getvalue())}).status_code, 302)
            event = Event.objects.get()
            photo = reverse("tixtar:poster", args=[event.pk])
            response = self.client.get(photo)
            self.assertEqual(response["Content-Type"], "image/jpeg")
            self.assertTrue(b"".join(response.streaming_content))
            self.client.force_login(get_user_model().objects.create_user("fan"))
            self.assertEqual(self.client.get(photo).status_code, 404)
            event.is_public = True
            event.save()
            self.assertIn(photo, self.client.get(self.events).json()["html"])
            response = self.client.get(photo)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(b"".join(response.streaming_content))
