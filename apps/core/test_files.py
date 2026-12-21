from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils.timezone import localdate
from PIL import Image

from apps.tixtar.models import EventList, EventRecord
from .tasks import export_records


class FileTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner")
        self.other = get_user_model().objects.create_user("other")
        self.client.force_login(self.owner)
        store = {"BACKEND": "django.core.files.storage.InMemoryStorage"}
        self.enterContext(self.settings(DEBUG=True, R2_ENABLED=False, STORAGES={
            "default": store, "user_uploads": store, "local_uploads": store,
            "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
        }))

    def test_private_image(self):
        bad = SimpleUploadedFile("fake.jpg", b"not jpeg")
        self.assertContains(self.client.post("/files/", {"image": bad}), "有效的 JPG")
        data = BytesIO()
        Image.new("RGB", (16, 16)).save(data, "PNG")
        upload = SimpleUploadedFile("photo.png", data.getvalue())
        response = self.client.post("/files/", {"image": upload})
        assign_url = response.url
        self.assertTrue(assign_url.endswith("/assign/"))
        self.assertContains(self.client.get(response.url), "選擇演出")
        response = self.client.get("/files/image/")
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertTrue(b"".join(response.streaming_content))
        download = "/files/image/download/"
        album = self.client.get("/tixtar/api/photos/").json()
        self.assertEqual(album["total"], 1)
        self.assertIn(assign_url.replace("/assign/", "/download/"), album["html"])
        response = self.client.get(download)
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="tixtar-show.jpg"')
        self.assertTrue(b"".join(response.streaming_content).startswith(b"\xff\xd8"))
        self.client.force_login(self.other)
        self.assertEqual(self.client.get("/files/image/").status_code, 404)
        self.assertEqual(self.client.get(download).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(download).status_code, 302)

    def test_r2_photo_download(self):
        from .models import MemberFiles

        MemberFiles.objects.create(owner=self.owner, image_key="members/show.jpg", image_on_r2=True)
        path = "/files/image/download/"
        self.assertEqual(self.client.get(path).status_code, 404)
        with self.settings(R2_ENABLED=True), patch("apps.core.files.storages") as stores:
            sign = stores["user_uploads"].url
            sign.return_value = "https://example.invalid/temporary"
            response = self.client.get(path)
            self.assertEqual(response.url, sign.return_value)
            self.assertIn("no-store", response["Cache-Control"])
            sign.assert_called_once_with("members/show.jpg", parameters={
                "ResponseContentDisposition": 'attachment; filename="tixtar-show.jpg"',
            })

    @override_settings(CSV_EXPORT_INLINE=False)
    def test_private_export(self):
        for user, title in ((self.owner, "=123"), (self.other, "private-record")):
            item = EventList.objects.create(name="show", code=user.username, owner=user)
            EventRecord.objects.create(event_list=item, date=localdate(), event_title=title)
        with patch.object(export_records, "apply_async") as enqueue:
            self.client.post("/files/export/")
            self.client.post("/files/export/")
            enqueue.assert_called_once()
            export_records.run(*enqueue.call_args.kwargs["args"])
        response = self.client.get("/files/download/")
        data = b"".join(response.streaming_content).decode("utf-8-sig")
        self.assertIn("合計 TWD", data)
        self.assertIn("'=123", data)
        self.assertNotIn("private-record", data)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get("/files/download/").status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get("/files/download/").status_code, 302)

    def test_direct_export_downloads_even_with_a_stale_job(self):
        from .models import MemberFiles

        member = MemberFiles.objects.create(owner=self.owner, export_status="pending")
        item = EventList.objects.create(name="測試", code="private-list", owner=self.owner)
        EventRecord.objects.create(event_list=item, date=localdate(), event_title="=123")
        self.assertEqual(self.client.get("/files/status/").json()["status"], "expired")
        with self.settings(CSV_EXPORT_INLINE=True):
            with patch.object(export_records, "apply_async") as enqueue:
                download = self.client.post("/files/export/")
                enqueue.assert_not_called()
            self.assertEqual(download.status_code, 200)
            self.assertEqual(download["Content-Disposition"], 'attachment; filename="tixtar.csv"')
            self.assertIn("'=123", b"".join(download.streaming_content).decode("utf-8-sig"))
            member.refresh_from_db()
            self.assertEqual(member.export_status, "pending")
            self.client.force_login(self.other)
            other = self.client.post("/files/export/")
            self.assertNotIn(b"123", b"".join(other.streaming_content))
            self.client.logout()
            self.assertEqual(self.client.post("/files/export/").status_code, 302)

    def test_photo_assignment_and_permissions(self):
        from apps.tixtar.models import Event, ShowPhoto
        buf = BytesIO()
        Image.new("RGB", (20, 20)).save(buf, "PNG")
        def upload():
            return SimpleUploadedFile("photo.png", buf.getvalue())
        event = Event.objects.create(title="Summer", artist="Sky", venue="Taipei")
        res = self.client.post("/tixtar/records/create/", {
            "event": event.pk, "event_title": event.title, "date":"2027-08-01", "photo":upload(),
        })
        self.assertEqual(res.status_code, 302)
        photo = ShowPhoto.objects.get()
        self.assertEqual(photo.record.event, event)
        albums=self.client.get("/tixtar/api/albums/").json()
        self.assertEqual(albums["total"],1)
        self.assertIn("Sky",albums["html"])
        self.assertEqual(self.client.get("/tixtar/api/photos/",{"album":":Summer","year":2027,"performer":"Sky"}).json()["total"],1)
        self.assertEqual(photo.record.event_list.owner, self.owner)
        self.assertContains(self.client.get("/files/", {"record":photo.record_id}), f"?record={photo.record_id}")
        self.assertIn("Summer", self.client.get("/tixtar/api/photos/").json()["html"])
        url = self.client.post("/files/", {"image":upload()}).url
        self.assertEqual(self.client.get("/tixtar/api/photos/").json()["total"], 2)
        choices = "/tixtar/api/choices/"
        for period in ("events", "records"):
            self.assertEqual(self.client.get(choices, {"period":period, "q":"Sky"}).json()["total"], 1)
        secret = Event.objects.create(title="Secret", owner=self.other, is_public=False)
        self.assertEqual(self.client.post(url, {"target":f"event:{secret.pk}"}).status_code,404)
        self.assertEqual(self.client.post(url, {"target":f"event:{event.pk}"}).status_code,302)
        self.assertEqual(ShowPhoto.objects.latest("pk").event, event)
        self.assertEqual(self.client.post(url, {"target":f"record:{photo.record_id}"}).status_code,302)
        self.assertEqual(self.client.get("/tixtar/api/photos/", {"record":photo.record_id}).json()["total"],2)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get("/tixtar/api/photos/").json()["total"],0)
        self.assertEqual(self.client.get(choices, {"period":"records"}).json()["total"],0)
        for path in (url, url.replace("assign/", ""), url.replace("assign/", "download/")):
            self.assertEqual(self.client.get(path).status_code,404)
        self.assertEqual(self.client.post(url, {"target":"none"}).status_code,404)

    def test_explore_periods(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.tixtar.models import Event
        now = timezone.now()
        for title, offset, end in (("past",-2,None),("next",2,None),("ongoing",-1,1),("over",0,-1)):
            Event.objects.create(title=title, artist="Sora", city="Taipei", venue="Arena",
                                 event_date=now+timedelta(days=offset),
                                 end_date=now+timedelta(hours=end) if end else None)
        Event.objects.create(title="TBA", artist="Sora")
        Event.objects.create(title="private", artist="Sora", is_public=False, owner=self.other)
        self.assertContains(self.client.get("/"), "搜尋演唱會或藝人")
        self.assertContains(self.client.get("/tixtar/explore/"), "即將舉行")
        for period, expected in (("all",5), ("past",2), ("upcoming",2)):
            for q in ("Sora","Taipei","Arena"):
                data = self.client.get("/tixtar/api/events/", {"period":period,"q":q}).json()
                self.assertEqual(data["total"], expected if q=="Sora" else min(expected,4))
                if period=="upcoming":
                    self.assertIn("ongoing",data["html"])
                    self.assertNotIn(">over<",data["html"])

    def test_photo_delete_is_owner_only(self):
        from apps.tixtar.models import ShowPhoto
        from django.urls import reverse
        photo = ShowPhoto.objects.create(owner=self.owner, image_key="members/del.jpg", image_on_r2=False)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(reverse("core:photo-delete", args=[photo.pk])).status_code, 404)
        self.assertTrue(ShowPhoto.objects.filter(pk=photo.pk).exists())
        self.client.force_login(self.owner)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(reverse("core:photo-delete", args=[photo.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertFalse(ShowPhoto.objects.filter(pk=photo.pk).exists())
