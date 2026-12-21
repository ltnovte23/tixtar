from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class TicketListing(models.Model):
    class Kind(models.TextChoices):
        TRANSFER = "transfer", "原價讓票"
        EXCHANGE = "exchange", "換票"
        WANTED = "wanted", "求票"

    class Handoff(models.TextChoices):
        OFFICIAL = "official", "官方轉票"
        IN_PERSON = "in_person", "面交"
        TOGETHER = "together", "一起入場"
        DISCUSS = "discuss", "私訊討論"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    kind = models.CharField("刊登類型", max_length=10, choices=Kind.choices)
    title = models.CharField("節目名稱", max_length=200)
    venue = models.CharField("地點", max_length=100, blank=True)
    show_date = models.DateField("日期")
    area = models.CharField("區域", max_length=80)
    quantity = models.PositiveSmallIntegerField(
        "數量", validators=[MinValueValidator(1)]
    )
    face_price = models.PositiveIntegerField("價錢（每張 NT$）")
    platform = models.CharField("售票平台", max_length=80, blank=True)
    handoff = models.CharField("交易方式", max_length=12, choices=Handoff.choices)
    adjacent = models.BooleanField("連號", default=False)
    named_ticket = models.BooleanField("實名制", default=False)
    wanted = models.CharField("想交換的場次、票區與張數", max_length=240, blank=True)
    notes = models.TextField("補充說明", max_length=600, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["closed_at", "-created_at", "-id"], name="ticket_listing_status_idx"),
        ]

    @property
    def closed_label(self):
        return {self.Kind.TRANSFER: "已售出", self.Kind.EXCHANGE: "已換出", self.Kind.WANTED: "已徵到"}[self.kind]

    @property
    def status_label(self):
        if self.deleted_at:
            return "已刪除刊登"
        if self.closed_at:
            return self.closed_label
        return {self.Kind.TRANSFER: "開放讓票", self.Kind.EXCHANGE: "開放換票", self.Kind.WANTED: "求票中"}[self.kind]


class TicketConversation(models.Model):
    listing = models.ForeignKey(TicketListing, on_delete=models.CASCADE, related_name="conversations")
    interested_member = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["listing", "interested_member"], name="ticket_conversation_member_unique"
            ),
        ]
        indexes = [models.Index(fields=["-updated_at", "-id"], name="ticket_thread_updated_idx")]


class TicketComment(models.Model):
    listing = models.ForeignKey(TicketListing, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    body = models.TextField("留言", max_length=800)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["listing", "-id"], name="ticket_comment_listing_idx")]


class TicketMessage(models.Model):
    conversation = models.ForeignKey(
        TicketConversation, on_delete=models.CASCADE, related_name="messages"
    )
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    body = models.TextField("訊息", max_length=800)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["conversation", "-id"], name="ticket_message_thread_idx")]
