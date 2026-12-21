import re
from unittest.mock import patch

from allauth.account.models import EmailAddress
from django.core import mail
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse


@override_settings(
    ACCOUNT_RATE_LIMITS=False,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    ACCOUNT_SIGNUP_FIELDS=["username*", "email*", "password1*", "password2*"],
    ACCOUNT_EMAIL_VERIFICATION="mandatory",
    ACCOUNT_EMAIL_VERIFICATION_BY_CODE_ENABLED=True,
    ACCOUNT_EMAIL_VERIFICATION_SUPPORTS_RESEND=2,
)
class SignupCodeTests(TestCase):
    def test_duplicate_signup_email_links_to_public_site(self):
        user = get_user_model().objects.create_user("old", "fan@example.com", "test-password")
        EmailAddress.objects.create(user=user, email=user.email, primary=True, verified=True)
        with self.settings(ALLOWED_HOSTS=["127.0.0.1"]):
            self.client.post(reverse("account_signup"), {
                "username": "newfan", "email": user.email, "display_name": "Fan",
                "password1": "Long-test-28593!", "password2": "Long-test-28593!",
            }, HTTP_HOST="127.0.0.1:8000")
        message = mail.outbox[-1]
        self.assertIn("已註冊", message.subject)
        for body in (message.body, message.alternatives[0].content):
            self.assertIn("https://tixtar-demo.ltnovte23.app/accounts/password/reset/", body)
            self.assertNotIn("127.0.0.1", body)

    def test_signup_password_rules(self):
        def submit(value):
            return self.client.post(reverse("account_signup"), {
                "username": "concertfan", "email": "fan@example.com", "display_name": "歌迷",
                "password1": value, "password2": value,
            })
        for value in ("short", "12345678", "concertfan"):
            self.assertIn("password1", submit(value).context["form"].errors)
        self.assertEqual(submit("582947136025").status_code, 302)

    def test_signup_verification(self):
        password = "Example-strong-482935!"
        email = "fan@example.com"
        response = self.client.post(reverse("account_signup"), {
            "username": "concertfan", "email": email, "display_name": "Fan",
            "password1": password, "password2": password,
        }, follow=True)
        self.assertTemplateUsed(response, "account/confirm_email_verification_code.html")
        self.assertNotIn("_auth_user_id", self.client.session)
        message = mail.outbox[0]
        code = re.search(r"\b[0-9]{6}\b", message.body)[0]
        self.assertIn(code, message.alternatives[0].content)
        url = reverse("account_email_verification_sent")
        self.client.post(url, {"code": "000000" if code != "000000" else "111111"})
        self.assertFalse(EmailAddress.objects.get(email=email).verified)
        self.client.post(url, {"code": code})
        self.assertTrue(EmailAddress.objects.get(email=email).verified)


@override_settings(
    ACCOUNT_RATE_LIMITS=False,
    EMAIL_BACKEND="apps.accounts.email_backend.ResendBackend",
    RESEND_API_KEY="test-only",
    RESEND_FROM_EMAIL="Tixtar <noreply@example.com>",
)
@patch("apps.accounts.email_backend.requests.post")
class ResendTests(TestCase):
    def signup(self):
        return self.client.post(reverse("account_signup"), {
            "username": "ticketfan", "email": "fan@example.com", "display_name": "Fan",
            "password1": "Long-test-28593!", "password2": "Long-test-28593!",
        }, follow=True)

    def test_signup_and_resend(self, post):
        post.return_value.status_code = 200
        response = self.signup()
        self.assertContains(response, "重新寄送驗證碼")
        self.assertEqual(post.call_args.args[0], "https://api.resend.com/emails")
        data = post.call_args.kwargs["json"]
        self.assertEqual(data["to"], ["fan@example.com"])
        self.assertEqual(data["from"], "Tixtar <noreply@example.com>")
        self.assertIn("歡迎加入", data["html"])
        url = reverse("account_email_verification_sent")
        self.client.post(url, {"action": "resend"})
        self.assertEqual(post.call_count, 2)
        data = post.call_args.kwargs["json"]
        code = re.search(r"\b[0-9]{6}\b", data["text"])[0]
        self.assertIn(code, data["html"])
        self.client.post(url, {"code": code})
        self.assertTrue(EmailAddress.objects.get(email="fan@example.com").verified)

    def test_delivery_error(self, post):
        post.return_value.status_code = 403
        self.assertContains(self.signup(), "暫時無法確認", status_code=503)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_existing_member(self, post):
        post.return_value.status_code = 200
        user = get_user_model().objects.create_user("old", "old@example.com", "test-password")
        self.client.post(reverse("account_login"), {"login": user.username, "password": "test-password"})
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertIn("一次性驗證碼", post.call_args.kwargs["json"]["html"])

# Create your tests here.
