from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import caches
from django.test import TestCase, override_settings
from django.utils import timezone
from allauth.account.models import EmailAddress
from .models import DirectoryName, Event, EventList, EventRecord, ListFollow, Plan, Report, Follow, Preferences
from .tasks import dispatch_reminders


@override_settings(CACHES={key:{"BACKEND":"django.core.cache.backends.locmem.LocMemCache","LOCATION":"hub-"+key}
                           for key in ("overview","default")},EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class HubTest(TestCase):
    def setUp(self):
        caches["overview"].clear()
        self.user = User.objects.create_user("demo")
        self.other = User.objects.create_user("other")
        self.client.force_login(self.user)
        self.now = timezone.now().replace(second=0,microsecond=0)
        self.start = self.now + timedelta(days=5)
        self.data = {"title":"Live", "artist":"Sky、Moon", "organizer":"Sun", "city":"台北",
                     "venue":"Arena","event_date":timezone.localtime(self.start).strftime("%Y-%m-%dT%H:%M")}
        self.assertEqual(self.client.post("/tixtar/events/create/",self.data).status_code,302)
        self.event = Event.objects.get()
        self.path = f"/tixtar/events/{self.event.pk}/"
        self.person = DirectoryName.objects.get(name="Sky")

    def test_ended_sales_and_edit_preview(self):
        from .discovery import tickets
        self.event.event_date = self.now - timedelta(days=2)
        self.event.poster_key = "poster.jpg"
        self.event.ticket_art_key = "banner.jpg"
        self.assertEqual(self.event.sale_label, "已結束")
        self.event.ticket_time = self.now - timedelta(days=4)
        self.event.ticket_link = "https://example.org/ticket"
        self.event.save()
        self.assertFalse(tickets(Event.objects.all(), {"sale": "open"}).exists())
        page = self.client.get(self.path)
        self.assertContains(page, "已結束")
        self.assertNotContains(page, "前往售票")
        edit = self.client.get(self.path + "edit/")
        self.assertContains(edit, "?art=cover")
        self.assertContains(edit, "?art=ticket")
        self.event.end_date = self.now + timedelta(hours=2)
        self.assertEqual(self.event.sale, "open")
        self.event.end_date = self.now
        self.assertEqual(self.event.sale, "ended")
        self.event.state = "cancelled"
        self.assertEqual(self.event.sale, "cancelled")

    @override_settings(R2_ENABLED=True)
    def test_public_poster_cache_never_uses_personal_or_unpublished_covers(self):
        endpoint = "/tixtar/api/public-events/"
        poster = self.path + "poster/"
        self.event.poster_key = "images/public.jpg"
        self.event.poster_on_r2 = True
        self.event.ticket_art_key = "images/ticket.jpg"
        self.event.ticket_art_on_r2 = True
        self.event.save()
        Plan.objects.create(owner=self.user, event=self.event, poster_key="images/personal.jpg", poster_on_r2=True)

        with patch("apps.tixtar.views.storages") as storage:
            sign = storage.__getitem__.return_value.url
            sign.side_effect = lambda key, **kwargs: f"https://images.example/{key}?signed=1"
            own = self.client.get(endpoint).json()["html"]
            self.assertIn(f'src="{poster}"', own)
            self.assertNotIn("images.example", own)
            personal = self.client.get(poster)
            self.assertRedirects(personal, "https://images.example/images/personal.jpg?signed=1", fetch_redirect_response=False)
            self.assertIn("no-store", personal["Cache-Control"])
            sign.reset_mock()

            self.client.logout()
            first = self.client.get(endpoint)
            self.assertIn("no-store", first["Cache-Control"])
            html = first.json()["html"]
            self.assertIn("https://images.example/images/public.jpg?signed=1", html)
            self.assertIn(f'data-poster-fallback="{poster}?art=cover"', html)
            self.client.force_login(self.other)
            self.assertIn("https://images.example/images/public.jpg?signed=1", self.client.get(endpoint).json()["html"])
            sign.assert_called_once()
            self.assertEqual(sign.call_args.args, ("images/public.jpg",))
            self.assertEqual(sign.call_args.kwargs["expire"], 60)

            self.event.is_public = False
            self.event.save(update_fields=["is_public"])
            self.assertNotIn("images.example", self.client.get(endpoint).json()["html"])
            self.client.logout()
            self.assertEqual(self.client.get(poster + "?art=cover").status_code, 404)
            sign.assert_called_once()

    def test_pages(self):
        self.assertEqual(self.event.people.count(),3)
        self.assertContains(self.client.get(self.path),"Google Calendar")
        self.assertContains(self.client.get(self.path+"edit/"),"編輯演出活動")
        for path in ("", "recap/", "calendar/mine/", f"profiles/{self.person.pk}/", "api/people/"):
            self.assertEqual(self.client.get("/tixtar/"+path).status_code,200)
        for mode in ("popular","sales","saved","history","attended","future","related"):
            r = self.client.get("/tixtar/api/collection/",{"mode":mode,"id":self.person.pk})
            self.assertEqual(r.status_code,200)

    def test_filters_and_duplicate(self):
        self.person.aliases="夜空"
        self.person.save()
        url="/tixtar/api/events/"
        self.assertEqual(self.client.get(url,{"q":"夜空","price":"paid","city":"台北"}).json()["total"],1)
        self.assertEqual(self.client.get(url,{"city":"台南"}).json()["total"],0)
        self.assertContains(self.client.post("/tixtar/events/create/",self.data),"相似活動")
        self.assertEqual(Event.objects.count(),1)
        self.assertEqual(self.client.post(self.path+"edit/",dict(self.data,title="changed")).status_code,302)
        self.assertContains(self.client.get(self.path),"changed")

    def test_owner_and_report(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(self.path,{"action":"report","reason":"場地有誤"}).status_code,302)
        self.assertEqual(Report.objects.count(),1)
        self.assertEqual(self.client.post(self.path+"edit/",self.data).status_code,404)
        self.assertEqual(self.client.post(self.path,{"action":"remove"}).status_code,404)
        self.client.post(self.path+"plan/",{"favorite":"1"})
        self.event.is_public=False
        self.event.save()
        self.assertEqual(self.client.get(self.path).status_code,404)
        self.assertEqual(self.client.get("/tixtar/api/collection/?mode=saved").json()["total"],0)
        self.assertNotContains(self.client.get("/tixtar/calendar.ics"),"Live")

    def test_calendar(self):
        r=self.client.post(self.path+"plan/",{"favorite":"1","status":"paid"})
        self.assertTrue(r.json()["favorite"])
        self.assertContains(self.client.get("/tixtar/calendar.ics"),"SUMMARY:Live")
        for view in ("month","week","agenda"):
            data=self.client.get("/tixtar/api/calendar/",{"scope":"mine","day":timezone.localdate(self.start),"view":view}).json()
            self.assertIn("Live",data["html"])
        self.client.force_login(self.other)
        self.assertEqual(self.client.get("/tixtar/api/calendar/",{"scope":"mine","day":timezone.localdate(self.start)}).json()["total"],0)

    def test_spending(self):
        group=EventList.objects.create(name="G",owner=self.user,code="A")
        row=EventRecord.objects.create(event_list=group,event=self.event,event_title="Live",date=timezone.localdate())
        path=f"/tixtar/records/{row.pk}/"
        self.assertEqual(self.client.post(path,{"ticket_cost":"300","food":"100","notes":"secret"}).status_code,302)
        self.assertContains(self.client.get(path),"secret")
        self.assertContains(self.client.get("/tixtar/recap/"),"NT$ 400")
        self.assertIn("400",self.client.get("/tixtar/api/expenses/").json()["html"])
        self.assertEqual(self.client.get("/tixtar/api/journal/").json()["total"],1)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(path).status_code,404)
        self.assertEqual(self.client.get("/tixtar/api/expenses/").json()["total"],0)

    def test_delivery(self):
        address=EmailAddress.objects.create(user=self.user,email="demo@example.invalid",verified=False,primary=True)
        plan=Plan.objects.create(event=self.event,owner=self.user,alerts=["show1440"])
        due=self.start-timedelta(days=1)
        with patch("django.utils.timezone.now", return_value=due):
            dispatch_reminders.run()
            self.assertFalse(mail.outbox)
            address.verified=True
            address.save()
            dispatch_reminders.run()
            dispatch_reminders.run()
            self.assertEqual(len(mail.outbox),1)
            self.assertIn("Live",mail.outbox[0].body)

    def test_list_panels(self):
        group = EventList.objects.create(name="巡演",code="x",owner=self.user)
        group.events.add(self.event)
        EventRecord.objects.create(event_list=group,event=self.event,event_title="Live",date=timezone.localdate())
        self.assertContains(self.client.get(f"/tixtar/lists/{group.pk}/"),"linked-search")
        paths = [f"/tixtar/api/{panel}/?mode=linked&id={group.pk}" for panel in ("collection","journal")]
        for path in paths:
            self.assertEqual(self.client.get(path).json()["total"],1)
        self.client.force_login(self.other)
        for path in paths:
            self.assertEqual(self.client.get(path).json()["total"],0)

    def test_reminders_and_follow(self):
        EmailAddress.objects.create(user=self.user,email="demo@example.invalid",verified=True,primary=True)
        self.client.post(f"/tixtar/profiles/{self.person.pk}/",{"notify":"on"})
        self.assertContains(self.client.get("/tixtar/"),"追蹤中")
        self.client.post("/tixtar/events/create/",dict(self.data,title="New show"))
        dispatch_reminders.run()
        dispatch_reminders.run()
        self.assertEqual(len(mail.outbox),1)
        self.assertIn("New show", mail.outbox[0].body)
        self.client.post(self.path, {"action":"remind","alerts":["change"]})
        self.event.state="cancelled"
        self.event.save()
        dispatch_reminders.run()
        self.assertEqual(len(mail.outbox),2)
        self.assertIn("已取消",mail.outbox[1].body)
        self.client.post(self.path, {"action":"remind"})
        self.assertEqual(Plan.objects.get().alerts,[])

    def test_public_list_collection_and_artist_organizer_notifications(self):
        group = EventList.objects.create(owner=self.other, name="Public picks", code="public-picks", is_public=True)
        private = EventList.objects.create(owner=self.other, name="Private picks", code="private-picks")
        organizer = DirectoryName.objects.get(kind="organizer", name="Sun")
        group.events.add(self.event)
        self.client.logout()
        self.assertContains(self.client.get("/tixtar/api/people/", {"q": "Sun"}), "Sun")
        self.assertContains(self.client.get(f"/tixtar/profiles/{organizer.pk}/"), "登入追蹤")
        self.assertEqual(self.client.get("/tixtar/api/people/", {"mode": "following"}).status_code, 401)
        self.assertEqual(self.client.get("/tixtar/api/saved-lists/").status_code, 401)
        self.client.force_login(self.user)
        EmailAddress.objects.create(user=self.user, email="subscriber@example.invalid", verified=True, primary=True)
        self.assertEqual(self.client.post(f"/tixtar/lists/{private.pk}/follow/").status_code, 404)
        self.assertEqual(self.client.get(f"/tixtar/lists/{group.pk}/follow/").status_code, 405)
        self.client.post(f"/tixtar/lists/{group.pk}/follow/", {"notify": "1"})
        self.assertContains(self.client.get("/tixtar/api/saved-lists/", {"q": "Public"}), group.name)
        self.client.post(f"/tixtar/profiles/{organizer.pk}/", {"notify": "1"})
        notify = self.client.post("/tixtar/events/create/", dict(self.data, title="New public date"))
        self.assertEqual(notify.status_code, 302)
        group.events.add(Event.objects.get(title="New public date"))
        from_list = Event.objects.create(title="New addition", event_date=self.start)
        group.events.add(from_list)
        group.events.add(Event.objects.create(title="Private addition", is_public=False, event_date=self.start))
        dispatch_reminders.run()
        dispatch_reminders.run()
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn("New public date", mail.outbox[0].body)
        self.assertIn("New addition", mail.outbox[1].body)
        self.assertIn("https://tixtar-demo.ltnovte23.app/tixtar/events/", mail.outbox[1].body)
        self.client.post(f"/tixtar/lists/{group.pk}/follow/", {"remove": "1"})
        self.assertFalse(ListFollow.objects.exists())
        self.assertEqual(self.client.get("/tixtar/api/saved-lists/").json()["total"], 0)

    @override_settings(R2_ENABLED=True)
    def test_credited_artist_without_docker_file_uses_public_thumbnail(self):
        with patch("apps.tixtar.photos.photo_credit_for", return_value={"author": "Example"}), \
                patch("apps.tixtar.photos.storages") as stores:
            backend = stores.__getitem__.return_value
            backend.open.side_effect = FileNotFoundError
            backend.url.return_value = "https://static.example/artist.webp"
            response = self.client.get("/tixtar/portraits/artist-example/")
            self.assertRedirects(response, backend.url.return_value, fetch_redirect_response=False)
            self.assertEqual(response.headers["Cache-Control"], "public, max-age=3600")
            self.assertEqual(backend.url.call_args.args, ("artist-avatars/artist-example.webp",))

    def test_conflict_ics_and_sale(self):
        self.client.post(self.path+"plan/",{"status":"ticket"})
        other = Event.objects.create(title="Other", event_date=self.start+timedelta(minutes=30),
                                     ticket_time=self.start-timedelta(minutes=30))
        self.assertContains(self.client.get(f"/tixtar/events/{other.pk}/"),"重疊")
        self.client.post(f"/tixtar/events/{other.pk}/plan/",{"favorite":"1","status":"sale"})
        events = self.client.get("/tixtar/api/calendar/",{"scope":"mine","day":timezone.localdate(self.start),"view":"week"}).json()
        self.assertIn("開賣",events["html"])
        self.assertContains(self.client.get("/tixtar/calendar.ics"),"BEGIN:VEVENT",count=2)
        self.client.post(self.path,{"action":"remove"})
        self.event.refresh_from_db()
        self.assertTrue(self.event.removed)
        self.assertEqual(Plan.objects.filter(event=self.event).count(), 1)
        events_after = self.client.get("/tixtar/api/events/").json()
        self.assertEqual(events_after["total"], 1)
        self.assertIn("Other", events_after["html"])
        self.assertNotIn("Live", events_after["html"])
        self.client.post(self.path,{"action":"restore"})
        self.event.refresh_from_db()
        self.assertFalse(self.event.removed)

    def test_public_detail_and_security_fixes(self):
        self.client.logout()
        home = self.client.get("/")
        self.assertContains(home, 'action="/tixtar/explore/"')
        self.assertNotContains(home, "Live")
        self.assertContains(self.client.get("/tixtar/api/public-events/"), "Live")
        self.event.is_public = False
        self.event.save()
        self.assertNotContains(self.client.get("/tixtar/api/public-events/"), "Live")
        self.event.is_public = True
        self.event.save()
        public = self.client.get(self.path)
        self.assertEqual(public.status_code, 200)
        self.assertContains(public, "application/ld+json")
        self.assertContains(public, "ticket-stub")
        self.assertNotContains(public, 'id="notify"')
        self.assertEqual(self.client.post(self.path, {"action": "remove"}).status_code, 302)
        self.event.refresh_from_db()
        self.assertFalse(self.event.removed)
        self.event.is_public = False
        self.event.save()
        self.assertEqual(self.client.get(self.path).status_code, 404)

        self.client.force_login(self.user)
        # Open redirect rejected on SupportGroupCreateView
        r = self.client.post("/tixtar/groups/create/", {
            "group_id": "g1", "display_name": "G1", "next": "https://evil.example/phish",
        })
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.url, "/tixtar/")

    def test_calendar_not_truncated_and_deletes(self):
        self.event.event_date = None
        self.event.save()
        for i in range(12):
            ev = Event.objects.create(title=f"Show-{i}", event_date=self.start)
            Plan.objects.create(owner=self.user, event=ev, favorite=True, status="paid")
        data = self.client.get("/tixtar/api/calendar/", {"scope":"mine","day": timezone.localdate(self.start)}).json()
        self.assertEqual(data["pages"], 1)
        self.assertEqual(data["total"], 12)
        self.assertIn("Show-11", data["html"])
        for page, size in [(1,9),(2,3)]:
            for path in ("collection/?mode=saved", "calendar/?scope=mine&view=agenda&day="+str(timezone.localdate(self.start))):
                result = self.client.get(f"/tixtar/api/{path}&page={page}").json()
                self.assertEqual((result["pages"],result["page"]), (2,page))
                marker = 'class="show-tile"' if path.startswith("collection") else 'class="slot '
                self.assertEqual(result["html"].count(marker), size)

        group = EventList.objects.create(name="DelList", owner=self.user, code="DEL")
        rec = EventRecord.objects.create(event_list=group, event_title="Rec", date=timezone.localdate())
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(f"/tixtar/records/{rec.pk}/", {"action": "delete"}).status_code, 404)
        self.assertEqual(self.client.post(f"/tixtar/lists/{group.pk}/delete/").status_code, 404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(f"/tixtar/records/{rec.pk}/", {"action": "delete"}).status_code, 302)
        self.assertFalse(EventRecord.objects.filter(pk=rec.pk).exists())
        self.assertEqual(self.client.post(f"/tixtar/lists/{group.pk}/delete/").status_code, 302)
        self.assertFalse(EventList.objects.filter(pk=group.pk).exists())

    def test_personal_poster_is_private(self):
        from io import BytesIO
        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        store = {"BACKEND": "django.core.files.storage.InMemoryStorage"}
        with override_settings(R2_ENABLED=False, STORAGES={
            "default": store, "user_uploads": store, "local_uploads": store,
            "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
        }):
            buf = BytesIO()
            Image.new("RGB", (24, 24), (200, 40, 60)).save(buf, "PNG")
            upload = SimpleUploadedFile("mine.png", buf.getvalue(), content_type="image/png")

            # Other (non-owner) user can customize the poster privately
            self.client.force_login(self.other)
            url = f"/tixtar/events/{self.event.pk}/my-poster/"
            with self.captureOnCommitCallbacks(execute=True):
                r = self.client.post(url, {"poster": upload})
            self.assertEqual(r.status_code, 302)
            self.assertContains(self.client.get(self.path), "個人海報")
            self.assertEqual(self.client.get(f"/tixtar/events/{self.event.pk}/poster/").status_code, 200)
            self.assertIn("個人 ·", self.client.get("/tixtar/api/events/").json()["html"])

            # Event owner & anonymous visitor CANNOT see the other user's personal poster
            self.client.force_login(self.user)
            self.assertNotContains(self.client.get(self.path), "目前僅自己可見")
            self.assertEqual(self.client.get(f"/tixtar/events/{self.event.pk}/poster/").status_code, 404)
            self.client.logout()
            self.assertEqual(self.client.get(f"/tixtar/events/{self.event.pk}/poster/").status_code, 404)
            self.assertEqual(self.client.post(url, {"action": "reset"}).status_code, 302)

            # Other user resets back to default
            self.client.force_login(self.other)
            with self.captureOnCommitCallbacks(execute=True):
                r = self.client.post(url, {"action": "reset"})
            self.assertEqual(r.status_code, 302)
            self.assertEqual(Plan.objects.get(owner=self.other, event=self.event).poster_key, "")
            self.assertEqual(self.client.get(f"/tixtar/events/{self.event.pk}/poster/").status_code, 404)

    def test_artist_role_labels_split_cleanly(self):
        from .discovery import split_names
        self.assertEqual(
            split_names("1.惠利 歌手 : NEXZ 2.成韓彬 出席演員：金宣虎"),
            ["惠利", "NEXZ", "成韓彬", "金宣虎"],
        )
        self.assertEqual(
            split_names("主持人：周子瑜、成韓彬  出席演員：金宣虎、高胤禎  歌手 : 浪花男子、NEXZ"),
            ["周子瑜", "成韓彬", "金宣虎", "高胤禎", "浪花男子", "NEXZ"],
        )
        event = Event.objects.create(
            title="Awards",
            artist="主持人：周子瑜、成韓彬  出席演員：金宣虎  歌手 : 浪花男子、NEXZ",
            event_date=self.start,
        )
        from .discovery import link_people
        link_people(event)
        names = set(event.people.filter(kind="artist").values_list("name", flat=True))
        self.assertEqual(names, {"周子瑜", "成韓彬", "金宣虎", "浪花男子", "NEXZ"})
        self.assertFalse(DirectoryName.objects.filter(name__contains="出席演員").exists())
        self.assertFalse(DirectoryName.objects.filter(name__contains="歌手").exists())
        self.assertFalse(DirectoryName.objects.filter(name__contains="主持人").exists())

    def test_annual_budget_and_public_flag(self):
        self.client.post("/tixtar/recap/?year=2025",{"budget":15000})
        self.assertContains(self.client.get("/tixtar/recap/?year=2025"),"15000")
        self.assertNotContains(self.client.get("/tixtar/recap/?year=2024"),"15000")
        self.client.post(self.path+"edit/",dict(self.data,is_private="on",artist="Secret"))
        self.assertFalse(DirectoryName.objects.filter(name="Secret").exists())
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.path).status_code,404)

    def test_annual_tickets(self):
        today = timezone.localdate()
        url = f"/tixtar/api/stubs/?year={today.year}"
        group = EventList.objects.create(owner=self.user, code="album2026", name="Live")
        self.event.event_date = self.now
        self.event.save()
        plan = Plan.objects.create(owner=self.user, event=self.event, status="seen")
        self.assertContains(self.client.get(url), "Arena")
        for i in range(2):
            EventRecord.objects.create(event_list=group, event=self.event, event_title="Live", date=today)
        for i in range(9):
            EventRecord.objects.create(event_list=group, event_title=f"Manual{i}", date=today)
        for days in (1, -366):
            EventRecord.objects.create(event_list=group, event_title="Excluded", date=today+timedelta(days=days))
        first = self.client.get(url).json()
        self.assertEqual(first["html"].count("data-ticket"), 9)
        self.assertEqual(self.client.get(url+"&page=2").json()["html"].count("data-ticket"), 1)
        self.assertEqual(self.client.get(url+"&q=Sky").json()["html"].count("data-ticket"), 1)
        plan.status = "miss"
        plan.save()
        self.assertNotIn("data-ticket", self.client.get(url+"&q=Sky").json()["html"])
        self.client.force_login(self.other)
        self.assertNotIn("data-ticket", self.client.get(url).json()["html"])
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 401)

    def test_public_calendar(self):
        url = "/tixtar/api/calendar/"
        day = timezone.localdate(self.start)
        self.event.is_public = True
        self.event.ticket_time = self.start - timedelta(minutes=1)
        self.event.save()
        for hidden in [dict(is_public=False), dict(removed=True), dict(state="cancelled")]:
            Event.objects.create(owner=self.user, title="Hidden", event_date=self.start, **hidden)
        group = EventList.objects.create(owner=self.user, code="private", name="Private")
        EventRecord.objects.create(event_list=group, event_title="Secret", date=day)
        Plan.objects.create(owner=self.user, event=self.event, status="paid")
        data = self.client.get(url, {"day":day}).json()
        self.assertNotIn("paid", data["html"])
        self.assertNotIn("Secret", data["html"])
        self.client.logout()
        self.assertRedirects(self.client.get("/tixtar/calendar/"), "/tixtar/explore/#public-calendar")
        self.assertContains(self.client.get("/tixtar/explore/"), 'id="public-calendar-search"')
        self.assertEqual(self.client.get(url, {"scope":"mine"}).status_code, 401)
        self.assertEqual(self.client.post("/tixtar/calendar/").status_code, 302)
        self.assertEqual(self.client.get(self.path).status_code, 200)
        for mode in ("month", "week", "agenda"):
            result = self.client.get(url, {"view":mode, "day":day}).json()
            self.assertIn("Live", result["html"])
            self.assertNotIn("Hidden", result["html"])
            self.assertEqual(result["total"], 2)
        self.event.is_public = False
        self.event.save()
        self.assertEqual(self.client.get(url, {"day":day}).json()["total"], 0)

    def test_own_calendar_is_separate(self):
        self.event.is_public = False
        self.event.save()
        Event.objects.create(owner=self.other, title="Public", event_date=self.start)
        url = "/tixtar/api/calendar/"
        params = {"day":timezone.localdate(self.start), "scope":"mine"}
        for path in ("/tixtar/", "/tixtar/calendar/mine/"):
            self.assertContains(self.client.get(path), 'data-url="/tixtar/api/calendar/?scope=mine"')
        self.assertRedirects(self.client.get("/tixtar/calendar/"), "/tixtar/explore/#public-calendar")
        dashboard = self.client.get("/tixtar/")
        self.assertContains(dashboard, 'id="calendar-search"', count=1)
        self.assertNotContains(dashboard, 'id="public-calendar-search"')
        self.assertNotContains(dashboard, 'id="explore-search"')
        dashboard = self.client.get("/tixtar/explore/")
        self.assertNotContains(dashboard, 'id="calendar-search"')
        self.assertContains(dashboard, 'id="public-calendar-search"', count=1)
        self.assertLess(dashboard.content.index(b'id="undated"'), dashboard.content.index(b'id="public-calendar"'))
        self.assertContains(dashboard, 'class="hub-links calendar-actions"', count=1)
        self.assertContains(dashboard, 'data-url="/tixtar/api/calendar/"', count=1)
        self.assertNotContains(self.client.get("/tixtar/calendar/mine/"), 'id="public-calendar-search"')
        self.assertNotContains(self.client.get(url, params), "Live")
        self.assertNotContains(self.client.get("/tixtar/calendar.ics"), "SUMMARY:Live")
        self.client.post(self.path+"plan/", {"status":"ticket"})
        self.assertContains(self.client.get(url, params), "Live")
        self.assertNotContains(self.client.get(url, params), "Public")
        self.assertContains(self.client.get("/tixtar/calendar.ics"), "SUMMARY:Live")
        for code in ("a", "b"):
            EventList.objects.create(owner=self.user, code=code, name=code).events.add(self.event)
        self.assertEqual(self.client.get(url, params).json()["total"], 1)
        self.assertNotContains(self.client.get(url, {"day":params["day"]}), "Live")
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(url, params), "Live")
        self.client.logout()
        self.assertEqual(self.client.get("/tixtar/calendar/mine/").status_code, 302)

    def test_wallet(self):
        path = "/tixtar/api/wallet/"
        self.assertContains(self.client.get("/tixtar/"), 'id="wallet-search"')
        explore = self.client.get("/tixtar/explore/").content
        self.assertLess(explore.index(b'id="sales"'), explore.index(b'id="public-calendar"'))
        self.assertLess(explore.index(b'id="public-calendar"'), explore.index(b'id="directory"'))
        group = EventList.objects.create(owner=self.user, name="Tour", code="tour")
        today = timezone.localdate()
        Plan.objects.create(owner=self.user, event=self.event, status="paid")
        group.events.add(self.event)
        self.assertEqual(self.client.get(path).json()["total"], 1)
        for i in range(2):
            EventRecord.objects.create(event_list=group, event=self.event, event_title="Sky show",
                                       date=timezone.localdate(self.start), notes="HiddenMemo")
        for i in range(9):
            EventRecord.objects.create(event_list=group, event_title=f"Future{i}", date=today+timedelta(days=10))
        EventRecord.objects.create(event_list=group, event_title="Old", date=today-timedelta(days=400))
        for state in ("seen", "miss", "wish", "ticket"):
            show = Event.objects.create(title=state, event_date=self.now-timedelta(days=2) if state=="seen" else self.start)
            Plan.objects.create(owner=self.user, event=show, status=state)
        first = self.client.get(path).json()
        self.assertEqual(first["total"], 11)
        self.assertEqual(first["html"].count("data-ticket"), 9)
        self.assertIn("即將參加",first["html"])
        self.assertNotIn("HiddenMemo",first["html"])
        self.assertEqual(self.client.get(path,{"page":2}).json()["html"].count("data-ticket"), 2)
        self.assertEqual(self.client.get(path,{"q":"Arena"}).json()["total"], 1)
        past = self.client.get(path,{"mode":"attended"}).json()
        self.assertEqual(past["total"],2)
        combined = self.client.get(path, {"mode":"all"}).json()
        self.assertEqual(combined["total"], 14)
        self.assertEqual(combined["html"].count("data-ticket"), 9)
        last = self.client.get(path, {"mode":"all","page":2}).json()["html"]
        self.assertIn("已參加", last)
        self.assertIn("即將參加", last)
        self.assertIn("Old", last)
        self.assertIn("未能參加", last)
        self.assertIn("Old",past["html"])
        self.assertIn("已參加",past["html"])
        self.client.force_login(self.other)
        for mode in ("upcoming","attended"):
            self.assertEqual(self.client.get(path,{"mode":mode}).json()["total"],0)
        self.client.logout()
        self.assertEqual(self.client.get(path).status_code,401)

    def test_record_creation_reuses_list_and_opens_wallet(self):
        create = "/tixtar/records/create/"
        other_list = EventList.objects.create(owner=self.other, code="other", name="我的參加紀錄")
        for days in range(1, 12):
            response = self.client.post(create, {
                "event": Event.objects.create(title=f"Show{days}").pk, "date": timezone.localdate()-timedelta(days=days),
            })
            self.assertEqual(response.status_code, 302)
        group = EventList.objects.get(owner=self.user)
        self.assertEqual(group.name, "我的參加紀錄")
        self.assertEqual(group.records.count(), 11)
        self.assertFalse(other_list.records.exists())
        latest = group.records.latest("pk")
        self.assertEqual(response.url, f"/tixtar/?wallet_mode=attended&wallet_id={latest.pk}#wallet")
        data = self.client.get("/tixtar/api/wallet/", {"mode":"attended","id":latest.pk}).json()
        self.assertEqual(data["html"].count("data-ticket"),9)
        self.assertIn("wallet-grid",data["html"])
        self.assertIn("Show11",data["html"].split("</article>")[0])
        for i in range(2):
            response = self.client.post(create, {
                "event":self.event.pk, "event_title":"Live", "date":timezone.localdate(self.start),
            })
            self.assertIn("wallet_mode=upcoming", response.url)
        self.assertEqual(EventList.objects.filter(owner=self.user).count(),1)
        self.assertEqual(group.events.filter(pk=self.event.pk).count(),1)
        self.assertEqual(self.client.get("/tixtar/api/wallet/").json()["total"], 1)
        self.assertContains(self.client.get("/tixtar/"), f"/tixtar/lists/{group.pk}/")

    def test_list_search_and_public_visibility(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from io import BytesIO
        from PIL import Image
        def image(color):
            data = BytesIO()
            Image.new("RGB",(24,12),color).save(data,"PNG")
            return SimpleUploadedFile("cover.png",data.getvalue(),"image/png")

        store = {"BACKEND":"django.core.files.storage.InMemoryStorage"}
        self.enterContext(self.settings(R2_ENABLED=False, STORAGES={
            "default":store, "local_uploads":store, "user_uploads":store,
            "staticfiles":{"BACKEND":"django.contrib.staticfiles.storage.StaticFilesStorage"},
        }))
        private = Event.objects.create(owner=self.user, title="PrivateOne", is_public=False)
        Event.objects.create(owner=self.other, title="NotYours", is_public=False)
        Event.objects.create(owner=self.user, title="Removed", removed=True)
        for i in range(9):
            Event.objects.create(title=f"Tour{i}", venue="Arena")
        search = "/tixtar/api/list-options/"
        self.assertEqual(self.client.get(search).json()["total"],11)
        for term,count in (("Sky",1),("Live",1),("Arena",10),("NotYours",0)):
            self.assertEqual(self.client.get(search, {"q":term}).json()["total"], count)
        self.assertEqual(self.client.get(search, {"q":"Arena","page":2}).json()["html"].count("data-option="),1)
        create = "/tixtar/lists/create/"
        self.assertNotContains(self.client.get(create), "Tour8")
        fields = {"name":"Tour picks", "code":"hidden-code","events":[self.event.pk,private.pk]}
        self.client.post(create,dict(fields,cover=SimpleUploadedFile("bad.png",b"bad")))
        self.assertFalse(EventList.objects.exists())
        self.assertEqual(self.client.post(create,dict(fields,cover=image("blue"))).status_code,302)
        group = EventList.objects.get()
        self.assertFalse(group.is_public)
        self.assertEqual(group.events.count(),2)
        group.records.create(event_title="HiddenNote",date=timezone.localdate())
        url = f"/tixtar/lists/{group.pk}/"
        cover = url+"cover/"
        shows = f"/tixtar/api/list-shows/?id={group.pk}"
        edit = url+"edit/"
        old = b"".join(self.client.get(cover).streaming_content)
        for path in (create, edit):
            page = self.client.get(path)
            self.assertContains(page, 'id="list-options-search"')
            self.assertContains(page, 'data-panel="list-options"')
            self.assertNotContains(page, 'data-lazy="true"')
            self.assertNotContains(page, "完成選擇")
            self.assertNotContains(page, "Tour8")
        self.assertContains(self.client.get(edit),"data-picked=",count=2)
        self.client.force_login(self.other)
        for path in (cover,url,shows,edit):
            self.assertEqual(self.client.get(path).status_code,404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(edit,dict(fields,is_public="on",cover=image("red"))).status_code,302)
        self.client.logout()
        self.assertEqual(self.client.get(search).status_code,401)
        self.assertNotEqual(old,b"".join(self.client.get(cover).streaming_content))
        self.assertContains(self.client.get("/tixtar/api/public-lists/?q=picks"),"Tour picks")
        self.assertEqual(self.client.get(shows).json()["total"],1)
        self.assertContains(self.client.get(shows),"Live")
        for path in (url,shows,"/tixtar/api/public-lists/"):
            response = self.client.get(path)
            for text in ("hidden-code","PrivateOne","HiddenNote","journal-search"):
                self.assertNotContains(response,text)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(edit,fields).status_code,404)
        self.client.force_login(self.user)
        self.client.post(edit,fields)
        self.assertEqual(self.client.get(cover).status_code,200)
        self.client.logout()
        for path in (url,cover,shows):
            self.assertEqual(self.client.get(path).status_code,404)
        self.client.force_login(self.user)
        self.client.post(edit,dict(fields, remove_cover="on"))
        self.assertEqual(self.client.get(cover).status_code,404)

    def test_public_list_uses_public_poster_when_cover_is_missing(self):
        self.event.poster_key = "public.jpg"
        self.event.save(update_fields=["poster_key"])
        private = Event.objects.create(owner=self.user, title="Private poster", is_public=False, poster_key="private.jpg")
        group = EventList.objects.create(owner=self.user, name="Cover fallback", code="fallback", is_public=True)
        group.events.add(self.event, private)
        self.client.logout()
        path = "/tixtar/api/public-lists/?q=fallback"
        poster = f'/tixtar/events/{self.event.pk}/poster/?art=cover'
        self.assertIn(poster, self.client.get(path).json()["html"])
        self.assertContains(self.client.get(f"/tixtar/lists/{group.pk}/"), poster)
        self.event.removed = True
        self.event.save(update_fields=["removed"])
        html = self.client.get(path).json()["html"]
        self.assertNotIn(poster, html)
        self.assertNotIn("?art=cover", html)

    def test_publisher_edit_and_publish(self):
        self.event.is_public = False
        self.event.removed = True
        self.event.save()
        group = EventList.objects.create(owner=self.user, name="Draft", code="draft")
        edit = f"/tixtar/lists/{group.pk}/edit/"
        fields = dict(name="Published", code="draft", events=[self.event.pk], publish="1")
        event_fields = dict(self.data, title="Updated", is_private="on", publish="1")
        self.assertContains(self.client.get(edit), 'name="publish"')
        self.assertContains(self.client.get(self.path+"edit/"), 'name="publish"')
        self.assertEqual(self.client.post(edit, fields).status_code, 302)
        self.assertEqual(self.client.post(self.path+"edit/", event_fields).status_code, 302)
        self.assertIn("編輯清單與公開設定", self.client.get("/tixtar/api/public-lists/").json()["html"])
        self.assertIn("編輯活動與公開設定", self.client.get("/tixtar/api/events/").json()["html"])
        self.client.force_login(self.other)
        self.assertNotIn("編輯清單與公開設定", self.client.get("/tixtar/api/public-lists/").json()["html"])
        self.assertNotIn("編輯活動與公開設定", self.client.get("/tixtar/api/events/").json()["html"])
        self.assertEqual(self.client.post(edit, fields).status_code, 404)
        self.assertEqual(self.client.post(self.path+"edit/", event_fields).status_code, 404)
        self.client.logout()
        self.assertContains(self.client.get("/tixtar/api/public-lists/"), "Published")
        self.assertContains(self.client.get(f"/tixtar/api/list-shows/?id={group.pk}"), "Updated")

    def test_wallet_poster_selection_and_privacy(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.core.files.storage import storages
        from io import BytesIO
        from PIL import Image
        def image(color):
            out = BytesIO()
            Image.new("RGB", (40, 60), color).save(out, "PNG")
            return SimpleUploadedFile("poster.png", out.getvalue(), "image/png")

        store = {"BACKEND":"django.core.files.storage.InMemoryStorage"}
        self.enterContext(self.settings(R2_ENABLED=False, STORAGES={
            "default":store, "local_uploads":store,
            "staticfiles":{"BACKEND":"django.contrib.staticfiles.storage.StaticFilesStorage"},
        }))
        self.event.poster_key = storages["local_uploads"].save("original.png",image("red"))
        self.event.save()
        group = EventList.objects.create(owner=self.user, code="shows", name="Shows")
        group.records.create(event=self.event, event_title="Linked", date=timezone.localdate(self.start))
        manual = group.records.create(event_title="Manual",date=timezone.localdate()-timedelta(days=10))
        wallet = "/tixtar/api/wallet/"
        linked = f"/tixtar/wallet/event/{self.event.pk}/poster/"
        own = f"/tixtar/wallet/record/{manual.pk}/poster/"
        self.assertIn(f'src="{linked}"', self.client.get(wallet).json()["html"])
        self.assertIn(f'data-wallet-poster="{own}"', self.client.get(wallet+"?mode=attended").json()["html"])
        fallback = b"".join(self.client.get(linked).streaming_content)
        self.event.ticket_art_key = storages["local_uploads"].save("stub.png", image("green"))
        self.event.save(update_fields=["ticket_art_key"])
        original = b"".join(self.client.get(linked).streaming_content)
        self.assertNotEqual(original, fallback)
        with storages["local_uploads"].open(self.event.poster_key) as cover:
            self.assertEqual(cover.read(), fallback)
        crop = dict(action="crop", x=0,y=72,zoom=180)
        self.assertEqual(self.client.post(linked,crop).status_code,200)
        self.assertEqual(self.client.post(linked,dict(crop,zoom=301)).status_code,400)
        self.assertIn('data-x="0" data-y="72" data-zoom="180"',self.client.get(wallet).json()["html"])
        self.assertEqual(original,b"".join(self.client.get(linked).streaming_content))
        for url in [linked, own]:
            self.assertTrue(self.client.post(url,{"poster":image("blue")}).json()["ok"])
            blue = b"".join(self.client.get(url).streaming_content)
            self.assertNotEqual(blue, original)
            self.assertEqual(self.client.post(url,{"poster":image("green")}).status_code,200)
            green = b"".join(self.client.get(url).streaming_content)
            self.assertNotEqual(green,blue)
            self.assertEqual(self.client.post(url,{"poster":SimpleUploadedFile("fake.jpg", b"bad")}).status_code,400)
            self.assertEqual(b"".join(self.client.get(url).streaming_content),green)
        self.assertIn("data-custom", self.client.get(wallet).json()["html"])
        self.assertIn(f'src="{own}"', self.client.get(wallet+"?mode=attended").json()["html"])
        self.assertEqual(self.client.post(own,crop).status_code, 200)
        recap = self.client.get("/tixtar/api/stubs/", {"year":manual.date.year}).json()["html"]
        for html in (recap, self.client.get(wallet+"?mode=attended").json()["html"]):
            self.assertIn("wallet-grid",html)
            self.assertIn(f'src="{own}"',html)
            self.assertIn('data-x="0" data-y="72" data-zoom="180"',html)
        self.assertContains(self.client.get("/tixtar/recap/"), 'id="poster-editor"', count=1)
        self.client.force_login(self.other)
        self.assertEqual(b"".join(self.client.get(linked).streaming_content),original)
        self.assertEqual(self.client.get(own).status_code,404)
        self.assertEqual(self.client.post(own,{"action":"reset"}).status_code,404)
        self.client.force_login(self.user)
        for url in [linked, own]:
            self.assertTrue(self.client.post(url,{"action":"reset"}).json()["ok"])
        self.assertEqual(b"".join(self.client.get(linked).streaming_content),original)
        self.assertEqual(self.client.get(own).status_code,404)
        self.client.logout()
        self.assertEqual(self.client.get(linked).status_code,401)

    def test_event_directory_and_inline_group(self):
        create = self.client.get("/tixtar/events/create/")
        self.assertContains(create,"＋ 新增應援群組")
        for field in ("platform","country","city","venue"):
            url = "/tixtar/api/names/"+field+"/"
            self.assertContains(create,url)
            Event.objects.create(title="Secret",owner=self.other,is_public=False,**{field:"Hidden"})
            self.assertEqual(self.client.get(url,{"q":"Hidden"}).json()["total"],0)
            self.assertEqual(self.client.post(url,{"name":"Shared"}).status_code,201)
            self.assertIn("Shared", self.client.get(url,{"q":"sha"}).json()["names"])
        self.assertNotContains(self.client.get("/tixtar/api/people/"),"Shared")
        data = dict(inline=1,group_id="fan123",display_name="Fan club")
        response = self.client.post("/tixtar/groups/create/",data)
        self.assertEqual(response.status_code,201)
        self.assertEqual(self.client.post("/tixtar/groups/create/",data).status_code,400)
        self.client.post("/tixtar/events/create/",{"title":"New show","support_group":response.json()["id"]})
        self.assertEqual(Event.objects.get(title="New show").support_group.display_name,"Fan club")

    def test_record_picker(self):
        url = "/tixtar/records/create/"
        api = "/tixtar/api/record-options/"
        page = self.client.get(url)
        self.assertNotContains(page, "id_event_select")
        self.assertNotContains(page, "events-data")
        self.assertContains(page, "＋ 新增演出活動")
        hidden = Event.objects.create(title="Hidden", owner=self.other, is_public=False, venue="Arena")
        for i in range(9):
            Event.objects.create(title=f"Concert{i}", artist="Sky", venue="Arena")
        for query in ("Sky","Arena"):
            first = self.client.get(api,{"q":query}).json()
            self.assertEqual(first["total"],10)
            self.assertEqual(first["html"].count("data-option="),9)
            self.assertEqual(self.client.get(api,{"q":query,"page":2}).json()["html"].count("data-option="),1)
        self.assertIn("新增演出活動",self.client.get(api,{"q":"Hidden"}).json()["html"])
        for value in ("",hidden.pk):
            self.assertEqual(self.client.post(url,{"event":value,"date":"2025-01-01"}).status_code,200)
        self.assertFalse(EventRecord.objects.exists())
        group = EventList.objects.create(owner=self.user,code="tour",name="Tour")
        dest = f"/tixtar/lists/{group.pk}/records/create/"
        result = self.client.post("/tixtar/events/create/",{"title":"Encore","next":dest})
        event = Event.objects.get(title="Encore")
        self.assertEqual(result.url, f"{dest}?event_id={event.pk}")
        self.assertContains(self.client.get(result.url), "已選擇 Encore")
        self.assertEqual(self.client.post(dest,{"event":event.pk,"date":"2025-01-01"}).status_code,302)
        self.assertEqual(group.records.get().event_title,"Encore")
        self.client.logout()
        self.assertEqual(self.client.get(api).status_code,401)

    def test_edit_record_activity_picker(self):
        group = EventList.objects.create(owner=self.user,code="edited",name="我的參加紀錄")
        group.events.add(self.event)
        record = group.records.create(event=self.event,event_title="Live",date=timezone.localdate(),notes="memo")
        path = f"/tixtar/records/{record.pk}/"
        for page in (path, "/tixtar/records/create/", f"/tixtar/lists/{group.pk}/records/create/"):
            response = self.client.get(page)
            self.assertContains(response,'id="record-results" hidden')
            self.assertContains(response,'id="record-options-search" data-lazy="true"')
            self.assertNotContains(response,'id_event_select')
            self.assertContains(response,'＋ 新增演出活動')
        hidden = Event.objects.create(owner=self.other,title="Private",is_public=False)
        self.assertEqual(self.client.post(path,{"event":hidden.pk}).status_code,200)
        record.refresh_from_db()
        self.assertEqual(record.event,self.event)
        created = self.client.post("/tixtar/events/create/",{"title":"Encore","next":path,"venue":"Hall"})
        show = Event.objects.get(title="Encore")
        self.assertEqual(created.url, f"{path}?event_id={show.pk}")
        self.assertContains(self.client.get(created.url),"已選擇 Encore")
        response = self.client.post(path,{"event":show.pk,"venue":"Hall","date":"2025-05-07","notes":"memo"})
        self.assertRedirects(response,path)
        record.refresh_from_db()
        self.assertEqual((record.event,record.event_title,record.venue,str(record.date),record.notes),
                         (show,"Encore","Hall","2025-05-07","memo"))
        self.assertEqual(list(group.events.all()),[show])
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(path,{"event":hidden.pk}).status_code,404)

    def test_wallet_list_membership_and_visibility(self):
        group = EventList.objects.create(owner=self.user, name="Ideas", code="ideas")
        group.events.add(self.event)
        wallet = "/tixtar/api/wallet/?mode="
        self.assertEqual(self.client.get("/tixtar/").context["upcoming_count"], 0)
        for mode in ("upcoming","all","removed"):
            self.assertEqual(self.client.get(wallet+mode).json()["total"], 0)
        plan = Plan.objects.create(owner=self.user,event=self.event,status="paid")
        show = f"/tixtar/wallet/show/{self.event.pk}/visibility/"
        self.assertEqual(self.client.get(wallet+"all").json()["total"], 1)
        self.assertEqual(self.client.get(show).status_code,405)
        self.assertEqual(self.client.post(show,{"action":"remove"}).status_code,200)
        self.assertEqual(self.client.get(wallet+"all").json()["total"], 0)
        self.assertIn("還原票根",self.client.get(wallet+"removed").json()["html"])
        plan.refresh_from_db()
        self.assertEqual(plan.status,"paid")
        self.assertTrue(group.events.filter(pk=self.event.pk).exists())
        self.client.post(show,{"action":"restore"})
        self.assertEqual(self.client.get(wallet+"upcoming").json()["total"],1)
        day = timezone.localdate()
        for i in range(2):
            row = group.records.create(event=self.event,event_title="Same",date=day,notes="retained")
        path = f"/tixtar/wallet/record/{row.pk}/visibility/"
        self.client.force_login(self.other)
        for url in (show,path):
            self.assertEqual(self.client.post(url,{"action":"remove"}).status_code,404)
        self.client.force_login(self.user)
        self.client.post(path,{"action":"remove"})
        self.assertEqual(self.client.get(wallet+"all").json()["total"],0)
        self.assertEqual(self.client.get(wallet+"removed").json()["total"],1)
        self.assertEqual(self.client.get(f"/tixtar/api/stubs/?year={day.year}").json()["total"],1)
        self.assertEqual(group.records.filter(notes="retained").count(),2)
        self.client.post(path,{"action":"restore"})
        self.assertEqual(self.client.get(wallet+"all").json()["total"],1)
        self.client.logout()
        self.assertEqual(self.client.post(path,{"action":"remove"}).status_code,401)

    def test_optional_event_list_at_creation(self):
        url = "/tixtar/events/create/"
        mine = EventList.objects.create(owner=self.user,code="own",name="My Tour")
        other = EventList.objects.create(owner=self.other,code="other",name="Forbidden",is_public=True)
        origin = f"{url}?list={mine.pk}"
        self.assertContains(self.client.get(url), "不加入清單")
        self.assertContains(self.client.get(origin), "已選擇 My Tour")
        self.assertContains(self.client.post(url,{"title":"","target_list":mine.pk}),"已選擇 My Tour")
        self.client.post(origin,{"title":"Skipped","target_list":""})
        self.assertFalse(mine.events.exists())
        self.assertTrue(Event.objects.filter(title="Skipped").exists())
        self.assertEqual(self.client.post(url,dict(self.data,title="Chosen",target_list=mine.pk)).status_code,302)
        self.assertEqual(mine.events.get().title,"Chosen")
        self.assertEqual(self.client.get("/tixtar/api/wallet/?mode=all").json()["total"],0)
        self.assertEqual(self.client.post(url,{"title":"Blocked","target_list":other.pk}).status_code,200)
        self.assertFalse(Event.objects.filter(title="Blocked").exists())
        for i in range(9):
            EventList.objects.create(owner=self.user,code=f"own{i}",name=f"Work{i}")
        api = "/tixtar/api/list-targets/"
        self.assertEqual(self.client.get(api).json()["total"],10)
        self.assertEqual(self.client.get(api,{"page":2}).json()["html"].count("data-list-id"),1)
        self.assertEqual(self.client.get(api,{"q":"Tour"}).json()["total"],1)
        self.assertEqual(self.client.get(api,{"q":"Forbidden"}).json()["total"],0)
        second = EventList.objects.get(code="own0")
        chosen = [mine.pk, second.pk]
        self.assertContains(self.client.post(url, {"title":"","target_list":chosen}), 'name="target_list"', count=2)
        self.assertEqual(self.client.post(url, {"title":"Multi","target_list":chosen}).status_code,302)
        self.assertEqual(EventList.objects.filter(events__title="Multi").count(),2)
        self.client.post(url, {"title":"Denied","target_list":[mine.pk,other.pk]})
        self.assertFalse(Event.objects.filter(title="Denied").exists())
        self.client.logout()
        self.assertEqual(self.client.get(api).status_code,401)

    def test_calendar_explicit_and_private_removal(self):
        group = EventList.objects.create(owner=self.user, code="my", name="My")
        group.events.add(self.event)
        day = timezone.localdate(self.start)
        url = "/tixtar/api/calendar/"
        params = {"day":day, "scope":"mine"}
        self.client.post(self.path+"plan/", {"favorite":"1"})
        Plan.objects.filter(owner=self.user, event=self.event).update(alerts=["show60"], custom=self.start)
        self.assertEqual(self.client.get(url, params).json()["total"], 0)
        row = EventRecord.objects.create(event_list=group, event=self.event, event_title="Live", date=day)
        self.assertIn("Live", self.client.get(url, params).json()["stats"])
        path = f"/tixtar/calendar/show/{self.event.pk}/remove/"
        self.assertIn(path, self.client.get(url, params).json()["html"])
        self.assertNotIn(path, self.client.get(url, {"day":day}).json()["html"])
        self.assertEqual(self.client.get(path).status_code,405)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(path).status_code,404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(path).status_code,200)
        self.assertEqual(self.client.get(url,params).json()["total"],0)
        self.assertNotContains(self.client.get("/tixtar/calendar.ics"),"SUMMARY:Live")
        self.assertTrue(group.events.filter(pk=self.event.pk).exists())
        row.refresh_from_db()
        self.assertTrue(row.wallet_hidden)
        plan = Plan.objects.get(owner=self.user, event=self.event)
        self.assertEqual(plan.alerts, [])
        self.assertIsNone(plan.custom)
        self.assertNotIn("Live", self.client.get(url, params).json()["stats"])
        wallet = f"/tixtar/wallet/record/{row.pk}/visibility/"
        self.assertEqual(self.client.post(wallet, {"action": "restore"}).status_code, 200)
        self.assertIn("Live", self.client.get(url, params).json()["stats"])
        self.assertEqual(self.client.post(wallet, {"action": "remove"}).status_code, 200)
        self.assertEqual(self.client.get(url, params).json()["total"], 0)
        self.assertNotIn("Live", self.client.get(url, params).json()["stats"])
        self.assertIn("Live",self.client.get(url,{"day":day}).json()["html"])
        manual = EventRecord.objects.create(event_list=group,event_title="Manual",date=day)
        self.assertEqual(self.client.post(f"/tixtar/calendar/record/{manual.pk}/remove/").status_code,200)
        self.assertEqual(self.client.get(url,params).json()["total"],0)

    def test_only_event_publisher_can_delete_and_linked_records_survive(self):
        group = EventList.objects.create(owner=self.other, code="keep", name="Other member's list")
        record = EventRecord.objects.create(
            event_list=group, event=self.event, event_title=self.event.title, date=timezone.localdate(self.start)
        )
        group.events.add(self.event)
        target = self.path + "delete/"
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(target).status_code, 404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(target).status_code, 405)
        self.assertEqual(self.client.post(target).status_code, 302)
        self.assertFalse(Event.objects.filter(pk=self.event.pk).exists())
        record.refresh_from_db()
        self.assertIsNone(record.event_id)
        self.assertEqual(record.event_title, self.event.title)

    def test_marking_attended_reuses_existing_event_in_wallet_and_calendar(self):
        plan_url = self.path + "plan/"
        calendar = "/tixtar/api/calendar/"
        wallet = "/tixtar/api/wallet/"
        day = timezone.localdate(self.start)
        self.assertTrue(self.client.post(plan_url, {"status": "seen"}).json()["added_to_schedule"])
        self.assertEqual(self.client.get(wallet, {"mode": "attended"}).json()["total"], 1)
        self.assertEqual(self.client.get(calendar, {"scope": "mine", "day": day}).json()["total"], 1)
        plan = Plan.objects.get(owner=self.user, event=self.event)
        remove = f"/tixtar/calendar/show/{self.event.pk}/remove/"
        self.assertEqual(self.client.post(remove).status_code, 200)
        self.assertEqual(self.client.post(remove).status_code, 200)
        plan.refresh_from_db()
        self.assertEqual(plan.status, "")
        self.assertEqual(plan.removed_status, "seen")
        self.assertEqual(self.client.get(wallet, {"mode": "attended"}).json()["total"], 0)
        self.assertEqual(self.client.get(wallet, {"mode": "removed"}).json()["total"], 1)
        restore = f"/tixtar/wallet/show/{self.event.pk}/visibility/"
        self.assertEqual(self.client.post(restore, {"action": "restore"}).status_code, 200)
        plan.refresh_from_db()
        self.assertEqual(plan.status, "seen")
        self.assertEqual(plan.removed_status, "")
        group = EventList.objects.create(owner=self.user, code="already-seen", name="My record")
        record = EventRecord.objects.create(event_list=group, event=self.event, event_title="Live", date=day)
        for _ in range(2):
            self.assertEqual(self.client.post(plan_url, {"status": "seen"}).status_code, 200)
        self.assertEqual(Plan.objects.filter(owner=self.user, event=self.event).count(), 1)
        self.assertEqual(group.records.count(), 1)
        self.assertEqual(self.client.get(wallet, {"mode": "all"}).json()["total"], 1)
        self.assertEqual(self.client.get(wallet, {"mode": "upcoming"}).json()["total"], 0)
        self.assertEqual(self.client.get(calendar, {"scope": "mine", "day": day}).json()["total"], 1)
        self.client.post(f"/tixtar/wallet/record/{record.pk}/visibility/", {"action": "remove"})
        plan.refresh_from_db()
        self.assertEqual(plan.status, "")
        self.assertEqual(self.client.get(wallet, {"mode": "attended"}).json()["total"], 0)
        self.assertEqual(self.client.get(calendar, {"scope": "mine", "day": day}).json()["total"], 0)
        self.assertTrue(group.records.filter(pk=record.pk).exists())
        self.client.post(plan_url, {"status": "seen"})
        self.assertEqual(self.client.get(wallet, {"mode": "all"}).json()["total"], 1)
        self.assertEqual(self.client.get(calendar, {"scope": "mine", "day": day}).json()["total"], 1)
