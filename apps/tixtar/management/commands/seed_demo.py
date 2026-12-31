from datetime import datetime, time, timedelta
from secrets import token_urlsafe

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.tixtar.models import DirectoryName, Event, EventList, EventRecord, Plan
from apps.tixtar.ticket_models import TicketListing


class Command(BaseCommand):
    help = "Create fictional events and a local demo account in demo.sqlite3."

    def handle(self, *args, **options):
        if settings.SETTINGS_MODULE != "config.settings.demo":
            raise CommandError("Use --settings=config.settings.demo.")

        username = "tixtar-demo"
        email = "tixtar-demo@example.invalid"
        today = timezone.localdate()
        password = None
        with transaction.atomic():
            user, created = get_user_model().objects.get_or_create(
                username=username, defaults={"email": email},
            )
            if created:
                password = token_urlsafe(16)
                user.set_password(password)
                user.save(update_fields=["password"])
                EmailAddress.objects.create(
                    user=user, email=email, verified=True, primary=True,
                )
            elif user.email != email or user.is_staff or user.is_superuser:
                raise CommandError("The demo username is already in use.")

            artist, _ = DirectoryName.register("artist", "展示樂團")
            organizer, _ = DirectoryName.register("organizer", "展示製作")
            venue = "展示表演廳"
            show_list, _ = EventList.objects.get_or_create(
                code="tixtar-classroom-demo",
                defaults={"owner": user, "is_public": True, "name": "課堂展示清單"},
            )
            if show_list.owner_id != user.pk:
                raise CommandError("The demo list code is already in use.")

            for title, show_day, sale_day in (
                ("展示錄音室演出", today, None),
                ("展示夏夜演唱會", today + timedelta(days=14), today + timedelta(days=7)),
                ("展示巡演（日期待定）", None, None),
            ):
                event = Event.objects.filter(owner=user, title=title).order_by("pk").first()
                if event is None:
                    event = Event.objects.create(
                        owner=user, title=title, artist=artist.name,
                        organizer=organizer.name, city="台北", country="台灣",
                        venue=venue, category="演唱會", prices="NT$ 800",
                        description="此為 Tixtar 課堂展示用的虛構演出。",
                        event_date=self.local_time(show_day, 19),
                        ticket_time=self.local_time(sale_day, 12),
                    )
                event.people.add(artist, organizer)
                show_list.events.add(event)

                if title == "展示錄音室演出":
                    Plan.objects.get_or_create(
                        owner=user, event=event, defaults={"status": "seen"},
                    )
                    EventRecord.objects.get_or_create(
                        event_list=show_list, event=event,
                        defaults={
                            "event_title": event.title, "venue": venue,
                            "date": timezone.localdate(event.event_date) if event.event_date else today,
                            "ticket_cost": 800, "rating": 5, "notes": "課堂展示用紀錄",
                        },
                    )
                if title == "展示夏夜演唱會":
                    if not TicketListing.objects.filter(owner=user, title=title).exists():
                        TicketListing.objects.create(
                            owner=user, title=title, venue=venue, show_date=show_day,
                            kind=TicketListing.Kind.TRANSFER, area="A 區", quantity=1,
                            face_price=800, handoff=TicketListing.Handoff.OFFICIAL,
                            notes="展示用票券，請勿交易。",
                        )

        self.stdout.write(self.style.SUCCESS(f"Demo username: {username}"))
        if password:
            self.stdout.write(f"Demo password: {password}")
        else:
            self.stdout.write("Existing password kept. Use changepassword if needed.")

    @staticmethod
    def local_time(day, hour):
        if day is None:
            return None
        return timezone.make_aware(datetime.combine(day, time(hour)))
