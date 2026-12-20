from uuid import uuid4

import requests
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend
from django.shortcuts import render
from django.utils.deprecation import MiddlewareMixin


class DeliveryError(Exception):
    """Safe to display without exposing credentials or message contents."""


class DeliveryErrorMiddleware(MiddlewareMixin):
    def process_exception(self, request, exception):
        if isinstance(exception, DeliveryError):
            return render(request, "account/email_error.html", status=503)


class ResendBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        sent = 0
        for message in email_messages:
            if not message.recipients():
                continue
            try:
                self._send(message)
            except DeliveryError:
                if not self.fail_silently:
                    raise
            else:
                sent += 1
        return sent

    def _send(self, message):
        if not settings.RESEND_API_KEY or not settings.RESEND_FROM_EMAIL:
            raise DeliveryError("缺少 Resend 寄件設定。")
        if message.attachments:
            raise DeliveryError("目前寄信服務不支援附件。")
        payload = {
            "from": settings.RESEND_FROM_EMAIL,
            "to": message.to,
            "subject": message.subject,
            "html" if message.content_subtype == "html" else "text": message.body,
        }
        for field in ("cc", "bcc", "reply_to"):
            if getattr(message, field):
                payload[field] = getattr(message, field)
        for content, mimetype in getattr(message, "alternatives", []):
            if mimetype == "text/html":
                payload["html"] = content
        try:
            response = requests.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {settings.RESEND_API_KEY}",
                    "Idempotency-Key": str(uuid4()),
                },
                json=payload, timeout=10, allow_redirects=False,
            )
        except requests.RequestException:
            raise DeliveryError("無法確認寄送結果，請查看 Resend 紀錄。") from None
        if not 200 <= response.status_code < 300:
            raise DeliveryError(f"Resend 回應 HTTP {response.status_code}。")
