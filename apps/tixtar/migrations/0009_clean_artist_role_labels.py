from hashlib import sha256
import re

from django.db import migrations

_ROLE_LABEL = (
    r"主持人?|司儀|出席演員|演員|歌手|演出藝人|藝人|表演者|表演嘉賓|特別嘉賓|特別來賓"
    r"|嘉賓|來賓|開場嘉賓|暖場嘉賓|樂團|舞者|壓軸"
    r"|MC|Host|Hosts|Artist|Artists|Singer|Singers|Actor|Actors|Actress|Lineup|Guest|Guests|Opening|DJ|Special\s+Guest"
)
_ROLE_PREFIX_RE = re.compile(
    rf"(?:^|[、，,\s;/|；｜]+)(?:{_ROLE_LABEL})\s*[:：]\s*",
    re.IGNORECASE,
)
_INLINE_NUMBER_RE = re.compile(r"\s+(?=\d+[.、)）]\s*\S)")
_LIST_NUMBER_RE = re.compile(r"^\d+[.、)）]\s*")
_HAS_ROLE_RE = re.compile(rf"(?:{_ROLE_LABEL})\s*[:：]", re.IGNORECASE)


def _split_names(text, kind):
    if not text:
        return []
    if kind == "artist":
        cleaned = _ROLE_PREFIX_RE.sub("、", text)
        cleaned = _INLINE_NUMBER_RE.sub("、", cleaned)
        parts = re.split(r"[、，,\r\n]+", cleaned)
    else:
        parts = re.split(r"[、\r\n]+", text)
    result = []
    seen = set()
    for raw in parts:
        name = _LIST_NUMBER_RE.sub("", raw.strip()).strip() if kind == "artist" else raw.strip()
        if not name:
            continue
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(name)
    return result


def relink_events(apps, schema_editor):
    Event = apps.get_model("tixtar", "Event")
    DirectoryName = apps.get_model("tixtar", "DirectoryName")
    Follow = apps.get_model("tixtar", "Follow")

    for event in Event.objects.all():
        if not event.is_public or event.removed:
            event.people.clear()
            continue
        people = []
        seen = set()
        for kind in ("artist", "organizer"):
            for name in _split_names(getattr(event, kind), kind):
                normalized = name.casefold()
                identity = sha256(f"{kind}:{normalized}".encode()).hexdigest()
                person, _ = DirectoryName.objects.get_or_create(
                    identity=identity,
                    defaults={"kind": kind, "name": name, "normalized": normalized},
                )
                if person.pk not in seen:
                    seen.add(person.pk)
                    people.append(person)
        event.people.set(people)

    # Remove orphaned malformed artist rows (no shows, no followers, no manual profile data).
    for person in DirectoryName.objects.filter(kind="artist"):
        if not _HAS_ROLE_RE.search(person.name):
            continue
        has_profile = any([
            person.aliases, person.origin, person.profile_type,
            person.fans, person.website, person.instagram, person.portrait,
        ])
        if has_profile:
            continue
        if person.shows.exists() or Follow.objects.filter(person=person).exists():
            continue
        person.delete()


class Migration(migrations.Migration):
    dependencies = [
        ("tixtar", "0008_plan_poster_key_plan_poster_on_r2"),
    ]

    operations = [
        migrations.RunPython(relink_events, migrations.RunPython.noop),
    ]
