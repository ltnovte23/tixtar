from django import forms
from PIL import Image

from apps.core.files import clean_image
from .models import Event, EventList, EventRecord


class EventForm(forms.ModelForm):
    is_private = forms.BooleanField(required=False, label="設為私人活動")
    seating = forms.FileField(required=False, label="座位圖", widget=forms.FileInput(
        attrs={"accept": "image/jpeg,image/png,image/webp"}))
    ticket_art = forms.FileField(required=False, label="橫式票根圖片（選填）",
                                 widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}))
    poster = forms.FileField(required=False, label="演唱會海報", widget=forms.FileInput(
        attrs={"accept": "image/jpeg,image/png,image/webp"}))

    class Meta:
        model = Event
        fields = ["title", "artist", "organizer", "category", "is_private", "city", "venue",
                  "event_date", "end_date", "is_free", "ticket_time", "ticket_link",
                  "support_group", "support_info", "poster", "ticket_art", "country", "doors", "description",
                  "platform", "prices", "official", "organizer_url", "transit", "state", "seating"]
        widgets = {field: forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local", "class": "datetime-picker"})
                   for field in ("event_date", "end_date", "ticket_time")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["doors"].widget = forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local", "class": "datetime-picker"})
        self.initial.setdefault("is_private", not self.instance.is_public)
        for key in ("artist", "organizer", "platform", "country", "city", "venue"):
            self.fields[key].widget.attrs.update({
                "placeholder": "點選查看已有名稱，或輸入關鍵字" if key in ("artist", "organizer") else "點選搜尋或輸入新名稱",
                "autocomplete": "off", "aria-controls": f"picker-{key}",
                "aria-expanded": "false",
            })
        self.fields["category"].choices = [("", "選擇類型")] + Event.TYPES
        self.fields["support_info"].widget.attrs["rows"] = 3

    def save(self, commit=True):
        self.instance.is_public = not self.cleaned_data["is_private"]
        return super().save(commit=commit)

    def clean_seating(self):
        upload = self.cleaned_data.get("seating")
        if upload:
            try:
                return clean_image(upload)
            except (ValueError, OSError, Image.DecompressionBombError):
                raise forms.ValidationError("座位圖格式不符或超過 5 MB。")

    def clean_poster(self):
        return self._clean_art("poster")

    def clean_ticket_art(self):
        return self._clean_art("ticket_art")

    def _clean_art(self, field):
        upload = self.cleaned_data.get(field)
        if upload:
            try:
                return clean_image(upload)
            except (ValueError, OSError, Image.DecompressionBombError):
                raise forms.ValidationError("請選擇 JPG、PNG 或 WebP，最多 5 MB、1600 萬像素。")

    def clean(self):
        data = super().clean()
        if data.get("event_date") and data.get("end_date") and data["end_date"] <= data["event_date"]:
            self.add_error("end_date", "結束時間必須晚於開始時間。")
        if data.get("doors") and data.get("event_date") and data["doors"] > data["event_date"]:
            self.add_error("doors", "入場時間不可晚於開演時間。")
        for key in ("artist","organizer"):
            if key in data:
                data[key] = "、".join(dict.fromkeys(n.strip() for n in data[key].split("、") if n.strip()))
        for key in ("ticket_link", "official", "organizer_url"):
            if data.get(key) and not data[key].lower().startswith(("http://", "https://")):
                self.add_error(key, "僅接受 HTTP 或 HTTPS 網址。")
        return data


class EventCreateForm(EventForm):
    target_list = forms.ModelMultipleChoiceField(
        queryset=EventList.objects.none(), required=False, widget=forms.MultipleHiddenInput,
        label="活動清單", error_messages={"invalid_choice": "清單不存在或無法使用，請重新選擇。"},
    )


class EventRecordForm(forms.ModelForm):
    photo = forms.FileField(required=False, label="私人演出照片", widget=forms.FileInput(
        attrs={"accept": "image/jpeg,image/png,image/webp"}))

    def clean_photo(self):
        upload = self.cleaned_data.get("photo")
        if upload:
            try:
                return clean_image(upload)
            except (ValueError, OSError, Image.DecompressionBombError):
                raise forms.ValidationError("請選擇 JPG、PNG 或 WebP，最多 5 MB、1600 萬像素。")

    event = forms.ModelChoiceField(
        queryset=Event.objects.none(),
        required=False,
        label="選擇既有活動 (選填)",
        widget=forms.Select(attrs={'class': 'form-control', 'id': 'id_event_select'})
    )

    class Meta:
        model = EventRecord
        fields = ['event', 'event_title', 'date', 'venue', 'seat_info', 'is_ticket_collected', 'rating', 'notes', 'playlist', 'companions', *EventRecord.COSTS]
        widgets = {
            'date': forms.TextInput(attrs={'class': 'date-picker', 'placeholder': '請選擇參加日期'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['event'].label_from_instance = lambda obj: obj.title
    def clean(self):
        data = super().clean()
        for key in EventRecord.COSTS:
            if data.get(key) is None:
                data[key] = 0
        return data


class ReminderForm(forms.Form):
    alerts = forms.MultipleChoiceField(required=False, widget=forms.CheckboxSelectMultiple, choices=[
        ("sale1440","開賣前一天"),("sale60","開賣前一小時"),("sale10","開賣前十分鐘"),
        ("show4320","演出前三天"),("show1440","演出前一天"),("change","時間變更、延期或取消"),
        ("pickup","已購票但未取票，演出前兩天提醒")])
    custom = forms.DateTimeField(required=False, label="自訂提醒（台北時間）",
                                 widget=forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type":"datetime-local"}))


class EventListForm(forms.ModelForm):
    cover = forms.FileField(label="清單封面", required=False, widget=forms.FileInput(
        attrs={"accept": "image/jpeg,image/png,image/webp"}))
    remove_cover = forms.BooleanField(label="移除目前封面", required=False)

    class Meta:
        model = EventList
        fields = ["name", "code", "events", "is_public"]

    def clean_cover(self):
        upload = self.cleaned_data.get("cover")
        if upload:
            try:
                return clean_image(upload)
            except (ValueError, OSError, Image.DecompressionBombError):
                raise forms.ValidationError("請選擇有效的 JPG、PNG 或 WebP，最多 5 MB、1600 萬像素。")

    def clean(self):
        data = super().clean()
        if data.get("cover") and data.get("remove_cover"):
            self.add_error("cover", "請選擇更換或移除封面其中一項。")
        return data
