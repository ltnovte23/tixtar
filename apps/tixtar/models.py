from django.db import models
from django.contrib.auth.models import User
from .ticket_models import TicketComment, TicketConversation, TicketListing, TicketMessage

class SupportGroup(models.Model):
    group_id = models.CharField(max_length=50, unique=True, verbose_name="群組代號")
    display_name = models.CharField(max_length=100, verbose_name="群組顯示名稱")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="建立時間")

    def __str__(self):
        return self.display_name


class DirectoryName(models.Model):
    kind = models.CharField(max_length=12, choices=[("artist", "演出藝人"), ("organizer", "主辦方"), ("platform", "售票平台"), ("country", "國家／地區"), ("city", "城市"), ("venue", "場地")])
    name = models.CharField(max_length=1000)
    normalized = models.TextField()
    identity = models.CharField(max_length=64, unique=True)
    aliases = models.TextField("中英日韓名稱與別名", blank=True)
    origin = models.CharField("國籍／地區", max_length=80, blank=True)
    profile_type = models.CharField("個人／團體／公司", max_length=40, blank=True)
    fans = models.CharField("粉絲名稱", max_length=80, blank=True)
    website = models.URLField("官網", blank=True)
    instagram = models.URLField("Instagram", blank=True)
    portrait = models.URLField("官方照片網址", blank=True)
    followers = models.ManyToManyField(User, through="Follow", related_name="following")

    class Meta:
        indexes = [
            models.Index(fields=["kind", "normalized"], name="tixtar_dir_kind_norm_idx"),
        ]

    def __str__(self):
        return self.name

    @classmethod
    def register(cls, kind, name):
        from hashlib import sha256
        normalized = name.casefold()
        identity = sha256(f"{kind}:{normalized}".encode()).hexdigest()
        return cls.objects.get_or_create(identity=identity, defaults={
            "kind": kind, "name": name, "normalized": normalized,
        })


class Event(models.Model):
    description = models.TextField("活動介紹", blank=True)
    country = models.CharField("國家／地區", max_length=60, blank=True)
    doors = models.DateTimeField("入場時間", null=True, blank=True)
    platform = models.CharField("售票平台", max_length=100, blank=True)
    prices = models.CharField("票價與區域", max_length=400, blank=True)
    seat_key = models.CharField(max_length=255, blank=True, editable=False)
    seat_on_r2 = models.BooleanField(default=False, editable=False)
    official = models.URLField("活動官方來源", blank=True)
    organizer_url = models.URLField("主辦方官網", blank=True)
    transit = models.TextField("交通資訊", blank=True)
    state = models.CharField("公告狀態", choices=[("sold","已完售"),("postponed","延期"),("cancelled","已取消")], max_length=12, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    removed = models.BooleanField("已下架", default=False)
    people = models.ManyToManyField(DirectoryName, related_name="shows", blank=True)

    @property
    def sale(self):
        from django.utils import timezone
        now = timezone.now()
        if self.state in ("cancelled", "postponed"):
            return self.state
        if self.end_date:
            ended = self.end_date <= now
        else:
            ended = self.event_date and timezone.localdate(self.event_date) < timezone.localdate(now)
        if ended:
            return "ended"
        if self.state:
            return self.state
        if self.is_free:
            return "free"
        if not self.ticket_time:
            return "unknown"
        return "soon" if self.ticket_time > now else "open"

    @property
    def sale_label(self):
        return {"ended":"已結束", "free":"免費活動", "unknown":"售票待定", "soon":"即將開賣", "open":"售票中"}.get(
            self.sale, self.get_state_display())

    TYPES = [(s, s) for s in (
        "演唱會", "音樂節", "巡迴演出", "Live House", "粉絲見面會", "簽唱會",
        "簽名會", "舞台劇", "音樂劇", "舞蹈", "古典音樂", "DJ 派對", "喜劇",
        "展覽", "快閃活動", "應援活動", "直播", "其他",
    )]
    owner = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE)
    is_public = models.BooleanField(default=True, verbose_name="公開活動")
    category = models.CharField(max_length=30, choices=TYPES, blank=True, verbose_name="活動類型")
    organizer = models.CharField(max_length=200, blank=True, verbose_name="主辦方")
    end_date = models.DateTimeField(null=True, blank=True, verbose_name="結束時間")
    ticket_art_key = models.CharField(max_length=255, blank=True, editable=False)
    ticket_art_on_r2 = models.BooleanField(default=False, editable=False)
    poster_key = models.CharField(max_length=255, blank=True, editable=False)
    poster_on_r2 = models.BooleanField(default=False, editable=False)

    @classmethod
    def visible(cls, user):
        return cls.objects.filter(models.Q(is_public=True, removed=False) | models.Q(owner=user))

    title = models.CharField(max_length=200, verbose_name="活動名稱")
    artist = models.CharField(max_length=1000, blank=True, verbose_name="演出藝人")
    city = models.CharField(max_length=50, blank=True, verbose_name="城市")
    venue = models.CharField(max_length=100, blank=True, verbose_name="場地")
    event_date = models.DateTimeField(blank=True, null=True, verbose_name="活動演出時間")
    is_free = models.BooleanField(default=False, verbose_name="是否免費")
    ticket_time = models.DateTimeField(blank=True, null=True, verbose_name="售票時間")
    support_group = models.ForeignKey(SupportGroup, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="應援群組")
    ticket_link = models.URLField(blank=True, null=True, verbose_name="售票連結")
    support_info = models.TextField(blank=True, null=True, verbose_name="應援資訊")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="建立時間")

    class Meta:
        indexes = [
            models.Index(fields=["is_public", "removed", "event_date"], name="tixtar_ev_pub_date_idx"),
            models.Index(fields=["is_public", "removed", "ticket_time"], name="tixtar_ev_pub_tick_idx"),
            models.Index(fields=["city"], name="tixtar_ev_city_idx"),
            models.Index(fields=["category"], name="tixtar_ev_cat_idx"),
            models.Index(fields=["state"], name="tixtar_ev_state_idx"),
        ]

    def __str__(self):
        return self.title


class EventList(models.Model):
    is_public = models.BooleanField("公開清單", default=False)
    cover_key = models.CharField(max_length=255, blank=True, editable=False)
    cover_on_r2 = models.BooleanField(default=False, editable=False)

    @classmethod
    def visible(cls, user):
        visible = models.Q(is_public=True)
        if user.is_authenticated:
            visible |= models.Q(owner=user)
        return cls.objects.filter(visible)

    name = models.CharField(max_length=100, verbose_name="清單名稱")
    code = models.CharField(max_length=50, unique=True, verbose_name="清單代碼")
    owner = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name="擁有者")
    events = models.ManyToManyField(Event, blank=True, verbose_name="關聯活動")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="建立時間")

    class Meta:
        indexes = [
            models.Index(fields=["owner", "created_at"], name="tixtar_list_owner_dt_idx"),
        ]

    def __str__(self):
        return self.name


class EventRecord(models.Model):
    calendar_hidden = models.BooleanField(default=False, editable=False)
    wallet_hidden = models.BooleanField(default=False, editable=False)
    poster_crop = models.JSONField(default=dict, blank=True, editable=False)
    poster_key = models.CharField(max_length=255, blank=True, editable=False)
    poster_on_r2 = models.BooleanField(default=False, editable=False)
    notes = models.TextField("演出心得", blank=True)
    playlist = models.TextField("歌單", blank=True)
    companions = models.CharField("同行朋友", max_length=150, blank=True)
    rating = models.PositiveSmallIntegerField("評分", choices=[(i, "★"*i) for i in range(1,6)], null=True, blank=True)
    ticket_cost = models.PositiveIntegerField("門票", default=0, blank=True)
    transport = models.PositiveIntegerField("交通", default=0, blank=True)
    hotel = models.PositiveIntegerField("住宿", default=0, blank=True)
    food = models.PositiveIntegerField("餐飲", default=0, blank=True)
    merch = models.PositiveIntegerField("周邊", default=0, blank=True)
    COSTS = ("ticket_cost","transport","hotel","food","merch")

    @property
    def total(self):
        return sum(getattr(self, name) or 0 for name in self.COSTS)

    event = models.ForeignKey(Event, null=True, blank=True, on_delete=models.SET_NULL)
    event_list = models.ForeignKey(EventList, on_delete=models.CASCADE, related_name='records', null=True, blank=True, verbose_name="關聯清單")
    event_title = models.CharField(max_length=200, verbose_name="活動名稱")
    date = models.DateField(verbose_name="參加日期")  # 改為 DateField
    venue = models.CharField(max_length=100, blank=True, null=True, verbose_name="地點")
    seat_info = models.CharField(max_length=100, blank=True, null=True, verbose_name="座位資訊")
    is_ticket_collected = models.BooleanField(default=False, verbose_name="已取票")

    class Meta:
        indexes = [
            models.Index(fields=["event_list", "date"], name="tixtar_rec_list_date_idx"),
        ]

    def __str__(self):
        status = "已取票" if self.is_ticket_collected else "未取票"
        return f"{self.event_title} ({self.seat_info}) - {status}"

class ShowPhoto(models.Model):
    kind = models.CharField("照片類別", max_length=10, blank=True, choices=[
        ("stage","演出"),("ticket","票根"),("view","座位視角"),("merch","周邊")])
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    image_key = models.CharField(max_length=255)
    image_on_r2 = models.BooleanField(default=False)
    record = models.ForeignKey(EventRecord, related_name="photos", null=True, blank=True, on_delete=models.SET_NULL)
    event = models.ForeignKey(Event, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["owner", "created_at"], name="tixtar_photo_owner_dt_idx"),
        ]


class Follow(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    person = models.ForeignKey(DirectoryName, on_delete=models.CASCADE)
    notify = models.BooleanField(default=False)
    since = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner","person"], name="unique_follow")]


class ListFollow(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    event_list = models.ForeignKey(EventList, on_delete=models.CASCADE, related_name="subscriptions")
    notify = models.BooleanField(default=False)
    since = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner", "event_list"], name="unique_list_follow")]


class ListEventAddition(models.Model):
    event_list = models.ForeignKey(EventList, on_delete=models.CASCADE, related_name="additions")
    event = models.ForeignKey(Event, on_delete=models.CASCADE)
    added_at = models.DateTimeField(db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["event_list", "event"], name="unique_list_addition")]


class Plan(models.Model):
    calendar_hidden = models.BooleanField(default=False, editable=False)
    wallet_hidden = models.BooleanField(default=False, editable=False)
    removed_status = models.CharField(max_length=10, blank=True, editable=False)
    poster_crop = models.JSONField(default=dict, blank=True, editable=False)
    STATES = [("wish","想去"), ("sale","準備搶票"), ("paid","已購票"), ("ticket","已取票"),
              ("seen","已參加"), ("miss","未能參加")]
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="plans")
    status = models.CharField("參加狀態", max_length=10, choices=STATES, blank=True)
    favorite = models.BooleanField(default=False)
    poster_key = models.CharField(max_length=255, blank=True, editable=False)
    poster_on_r2 = models.BooleanField(default=False, editable=False)
    alerts = models.JSONField(default=list)
    custom = models.DateTimeField("自訂提醒時間", null=True, blank=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner","event"], name="unique_plan")]


class Preferences(models.Model):
    owner = models.OneToOneField(User, on_delete=models.CASCADE)
    weekly = models.BooleanField("每週寄送未來七天行程", default=False)
    budgets = models.JSONField(default=dict)


class Delivery(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    token = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner","token"], name="unique_reminder")]


class Report(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE)
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    reason = models.CharField("回報原因", max_length=500)
    handled = models.BooleanField("已處理", default=False)
    created_at = models.DateTimeField(auto_now_add=True)
