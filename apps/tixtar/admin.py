from django.contrib import admin
from django.db import transaction
from .models import SupportGroup, Event, EventList, EventRecord, DirectoryName, Report, Follow
from .discovery import link_people
from .overview_cache import cache_call

@admin.register(SupportGroup)
class SupportGroupAdmin(admin.ModelAdmin):
    list_display = ('group_id', 'display_name', 'created_at')
    search_fields = ('group_id', 'display_name')

@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ('title', 'artist', 'city', 'event_date', 'is_free')
    list_filter = ("removed","is_public","is_free","city","artist")
    actions = ["hide","restore"]
    exclude = ["people"]

    def save_model(self, request, obj, form, change):
        super().save_model(request,obj,form,change)
        link_people(obj)

    @admin.action(description="審核下架")
    def hide(self, request, queryset):
        for event in queryset:
            event.removed = True
            event.save(update_fields=["removed"])

    @admin.action(description="審核通過並恢復原可見範圍")
    def restore(self, request, queryset):
        for event in queryset:
            event.removed = False
            event.save(update_fields=["removed"])
            link_people(event)
    search_fields = ('title', 'artist', 'venue')

@admin.register(EventList)
class EventListAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'owner', 'created_at')
    search_fields = ('name', 'code', 'owner__username')
    filter_horizontal = ('events',)

@admin.register(EventRecord)
class EventRecordAdmin(admin.ModelAdmin):
    list_display = ('event_title', 'event_list', 'date', 'venue', 'seat_info', 'is_ticket_collected')
    list_filter = ('is_ticket_collected', 'date')
    search_fields = ('event_title', 'seat_info', 'venue')

@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ("event","reason","owner","created_at","handled")
    list_filter = ("handled",)
    list_editable = ("handled",)
    readonly_fields = ("event","owner","reason")


@admin.register(DirectoryName)
class DirectoryAdmin(admin.ModelAdmin):
    list_display = ("name","kind","origin","profile_type")
    search_fields = ("name","aliases")
    list_filter = ("kind",)
    readonly_fields = ("kind","name")
    exclude = ("normalized","identity")
    actions = ["merge"]

    def has_add_permission(self, request):
        return False

    @admin.action(description="合併同類型名稱，保留最早建立者並追加別名", permissions=["delete"])
    @transaction.atomic
    def merge(self, request, queryset):
        if not self.has_change_permission(request) or queryset.values("kind").distinct().count()!=1:
            self.message_user(request,"請選擇相同類型的名稱。",level="error")
            return
        main, *others = queryset.order_by("pk")
        for person in others:
            for follow in Follow.objects.filter(person=person):
                Follow.objects.get_or_create(owner=follow.owner,person=main)
            for event in person.shows.all():
                event.people.add(main)
                names = getattr(event,main.kind).split("、")
                updated = "、".join(dict.fromkeys(main.name if n.strip().casefold()==person.normalized else n for n in names))
                if len(updated) <= Event._meta.get_field(main.kind).max_length:
                    setattr(event,main.kind,updated)
                    event.save(update_fields=[main.kind])
            main.aliases = "、".join(filter(None,[main.aliases,person.name,person.aliases]))
            person.delete()
        main.save()
        transaction.on_commit(lambda: cache_call("delete_many",["events"]))
