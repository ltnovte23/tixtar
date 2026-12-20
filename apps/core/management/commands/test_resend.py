from django.core.mail import EmailMultiAlternatives
from apps.accounts.email_backend import DeliveryError
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email


class Command(BaseCommand):
    help = "透過 Resend API 寄送一封 Tixtar 測試信。"

    def add_arguments(self, parser):
        parser.add_argument("recipient")

    def handle(self, *args, **options):
        recipient = options["recipient"]
        try:
            validate_email(recipient)
        except ValidationError:
            raise CommandError("收件人信箱格式有誤。") from None
        message = EmailMultiAlternatives(
            subject="Tixtar 寄信測試", body="這是 Tixtar 的寄信測試，無須回覆。", to=[recipient]
        )
        message.attach_alternative("<h1>Tixtar</h1><p>這是寄信測試，無須回覆。</p>", "text/html")
        try:
            message.send()
        except DeliveryError as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write("Resend 已接受測試信，請確認收件匣。")
