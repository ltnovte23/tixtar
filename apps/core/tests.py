from urllib.parse import parse_qs, urlsplit

from allauth.socialaccount.models import SocialApp
from django.contrib.sites.models import Site
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.tixtar.models import EventList


@override_settings(DEBUG=True, ACCOUNT_EMAIL_VERIFICATION="none",
                   ACCOUNT_EMAIL_VERIFICATION_BY_CODE_ENABLED=False,
                   ACCOUNT_EMAIL_VERIFICATION_SUPPORTS_RESEND=False)
class TixtarPagesTests(TestCase):
    def test_guest_navigation(self):
        for path in ("/", "/greeting/", reverse("account_login"), reverse("account_signup")):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertTemplateUsed(response, "core/includes/navbar.html")
                self.assertContains(response, '<nav class="site-nav"', count=1)
                self.assertContains(response, 'core/css/navbar.css', count=1)

    def test_home_has_direct_guest_entry_links(self):
        home = self.client.get("/")
        self.assertContains(home, f'<a href="{reverse("tixtar:explore")}" class="btn-blue', count=2)
        self.assertContains(home, f'<a href="{reverse("account_login")}" class="bg-white', count=2)
        self.assertNotContains(home, "loginModal")

    def test_password_login_and_pages(self):
        user = get_user_model().objects.create_user(username="tester", password="test-password")
        client = Client(enforce_csrf_checks=True)
        login = reverse("account_login")
        login_page = client.get(login)
        self.assertNotContains(login_page, "使用 Google 登入")
        self.assertContains(login_page, 'name="login"')
        self.assertContains(login_page, 'name="password"')
        self.assertContains(client.get(reverse("account_signup")), "註冊")
        data = {"login": user.username, "csrfmiddlewaretoken": client.cookies["csrftoken"].value}
        self.assertFalse(client.post(login, dict(data, password="wrong")).wsgi_request.user.is_authenticated)
        self.assertRedirects(client.post(login, dict(data, password="test-password")), "/tixtar/")
        member_home = client.get("/")
        self.assertContains(member_home, "登出")
        item = EventList.objects.create(owner=user, name="test", code="test")
        for path in ("", "events/create/", "groups/create/", "records/create/",
                     "lists/create/", f"lists/{item.pk}/", f"lists/{item.pk}/edit/"):
            with self.subTest(path=path):
                response = client.get("/tixtar/" + path)
                self.assertContains(response, "主要導覽", count=1)
                self.assertTemplateUsed(response, "tixtar/base.html")
                self.assertTemplateUsed(response, "core/includes/navbar.html")
        self.assertContains(client.get(reverse("account_logout")), "登出")

    def test_google_authorization_redirect(self):
        app = SocialApp.objects.create(provider="google", name="test", client_id="example", secret="test")
        app.sites.add(Site.objects.get_current())
        action = reverse("google_login") + "?process=login"
        page = self.client.get(reverse("account_login"))
        self.assertContains(page, "使用 Google 登入", count=1)
        self.assertContains(page, "core/images/google-g.svg", count=1)
        self.assertContains(page, f'action="{action}"')
        response = self.client.post(action)
        url = urlsplit(response.url)
        self.assertEqual(url.hostname, "accounts.google.com")
        self.assertEqual(parse_qs(url.query)["redirect_uri"], ["http://testserver/accounts/google/login/callback/"])
