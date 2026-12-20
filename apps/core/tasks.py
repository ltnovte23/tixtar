import csv
import logging
from tempfile import TemporaryFile

from django.conf import settings
from django.core.files import File
from django.core.files.storage import storages

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task
def log_beat_heartbeat():
    logger.info("Tixtar Celery Beat heartbeat completed.")
    return "ok"


def csv_cell(value):
    text = str(value or "")
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\n", "\r")):
        return "'" + text
    return text


@shared_task
def export_records(member_pk, token):
    from apps.tixtar.models import EventRecord
    from .models import MemberFiles

    current = MemberFiles.objects.filter(pk=member_pk, export_id=token, export_status="pending")
    member = current.first()
    if not member:
        return
    try:
        storage = storages[settings.CSV_EXPORT_STORAGE]
        rows = EventRecord.objects.filter(event_list__owner_id=member.owner_id).order_by(
            "date", "pk"
        ).values_list("event_list__name", "event_title", "date", "venue", "seat_info", *EventRecord.COSTS)
        with TemporaryFile(mode="w+", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["清單", "演出", "日期", "地點", "座位","門票","交通","住宿","餐飲","周邊","合計 TWD"])
            for row in rows.iterator():
                writer.writerow([*map(csv_cell, row[:5]), *row[5:], sum(row[5:])])
            stream.flush()
            stream.buffer.seek(0)
            key = storage.save(f"exports/{token}.csv", File(stream.buffer))
        if not current.update(csv_key=key, export_status="ready"):
            storage.delete(key)
        elif member.csv_key:
            storage.delete(member.csv_key)
    except Exception:
        current.update(export_status="failed")
        raise
