import csv
from datetime import timedelta
from io import BytesIO, StringIO
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.core.files.storage import storages
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from kombu.exceptions import OperationalError
from PIL import Image, ImageOps
from redis.exceptions import RedisError

from .models import MemberFiles
from .tasks import csv_rows, export_records

EXPORT_TIMEOUT = timedelta(minutes=5)


def csv_download(owner_id):
    yield "\ufeff"
    chunk = StringIO(newline="")
    writer = csv.writer(chunk)
    for row in csv_rows(owner_id):
        writer.writerow(row)
        yield chunk.getvalue()
        chunk.seek(0)
        chunk.truncate()

def clean_image(upload):
    if not upload or upload.size > 5 * 1024 * 1024:
        raise ValueError
    with Image.open(upload, formats=("JPEG", "PNG", "WEBP")) as source:
        if source.width * source.height > 16000000:
            raise ValueError
        source.thumbnail((1600, 1600))
        image = ImageOps.exif_transpose(source).convert("RGB")
        output = BytesIO()
        image.save(output, "JPEG", quality=88)
        return ContentFile(output.getvalue())


def save_photo(content):
    storage = storages["user_uploads" if settings.R2_ENABLED else "local_uploads"]
    return storage.save(f"members/{uuid4().hex}.jpg", content)


def delete_stored_file(key, on_r2=False):
    if not key or (on_r2 and not settings.R2_ENABLED):
        return
    try:
        storage = storages["user_uploads" if on_r2 else "local_uploads"]
        storage.delete(key)
    except (OSError, BotoCoreError, ClientError):
        pass


@never_cache
@login_required
def dashboard(request):
    from apps.tixtar.models import EventRecord, ShowPhoto
    member, _ = MemberFiles.objects.get_or_create(owner=request.user)
    record = None
    if request.GET.get("record", "").isdigit():
        record = get_object_or_404(EventRecord, pk=request.GET["record"], event_list__owner=request.user)
    error = ""
    if request.method == "POST":
        try:
            content = clean_image(request.FILES.get("image"))
        except (ValueError, OSError, Image.DecompressionBombError):
            error = "請選擇有效的 JPG、PNG 或 WebP，最多 5 MB、1600 萬像素。"
        else:
            try:
                key = save_photo(content)
            except (OSError, BotoCoreError, ClientError):
                error = "圖片儲存失敗，請稍後再試。"
            else:
                kind = request.POST.get("kind","")
                if kind not in dict(ShowPhoto._meta.get_field("kind").choices):
                    kind = ""
                photo = ShowPhoto.objects.create(owner=request.user, record=record, image_key=key, kind=kind,
                                                 image_on_r2=settings.R2_ENABLED)
                member.image_key = key
                member.image_on_r2 = settings.R2_ENABLED
                member.save(update_fields=["image_key", "image_on_r2"])
                if record:
                    return redirect(f"{request.path}?record={record.pk}")
                return redirect("core:assign", pk=photo.pk)
    return render(request, "core/files.html", {"member": member, "error": error,
                                               "record": record, "direct_csv": settings.CSV_EXPORT_INLINE})


@never_cache
@login_required
def assign(request, pk):
    from apps.tixtar.models import Event, EventRecord, ShowPhoto
    photo = get_object_or_404(ShowPhoto, owner=request.user, pk=pk)
    if request.method == "POST":
        photo.record = photo.event = None
        target = request.POST.get("target", "")
        kind, _, value = target.partition(":")
        if kind == "event" and value.isdigit():
            photo.event = get_object_or_404(Event.visible(request.user), pk=value)
        elif kind == "record" and value.isdigit():
            photo.record = get_object_or_404(EventRecord, event_list__owner=request.user, pk=value)
        elif target != "none":
            raise Http404
        photo.save(update_fields=["event", "record"])
        return redirect("core:files")
    return render(request, "core/assign.html", {"photo": photo})


@never_cache
@login_required
def image(request, download=False, pk=None):
    from apps.tixtar.models import ShowPhoto
    member = (get_object_or_404(ShowPhoto, owner=request.user, pk=pk) if pk
              else get_object_or_404(MemberFiles, owner=request.user))
    if not member.image_key or (member.image_on_r2 and not settings.R2_ENABLED):
        raise Http404
    filename = "tixtar-show.jpg"
    if member.image_on_r2:
        params = {}
        if download:
            params["ResponseContentDisposition"] = f'attachment; filename="{filename}"'
        return redirect(storages["user_uploads"].url(member.image_key, parameters=params))
    try:
        return FileResponse(
            storages["local_uploads"].open(member.image_key),
            content_type="image/jpeg", as_attachment=download, filename=filename,
        )
    except FileNotFoundError:
        raise Http404


@require_POST
@login_required
def delete_photo(request, pk):
    from apps.tixtar.models import ShowPhoto
    photo = get_object_or_404(ShowPhoto, owner=request.user, pk=pk)
    key, on_r2 = photo.image_key, photo.image_on_r2
    with transaction.atomic():
        photo.delete()
        MemberFiles.objects.filter(owner=request.user, image_key=key).update(image_key="", image_on_r2=False)
        transaction.on_commit(lambda: delete_stored_file(key, on_r2))
    return redirect("core:files")


@require_POST
@login_required
@never_cache
def export(request):
    if settings.CSV_EXPORT_INLINE:
        return StreamingHttpResponse(
            csv_download(request.user.pk),
            content_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="tixtar.csv"'},
        )
    member, _ = MemberFiles.objects.get_or_create(owner=request.user)
    token = uuid4()
    now = timezone.now()
    claimed = MemberFiles.objects.filter(pk=member.pk).filter(
        ~Q(export_status="pending")
        | Q(export_started__isnull=True)
        | Q(export_started__lte=now - EXPORT_TIMEOUT)
    ).update(export_id=token, export_status="pending", export_started=now)
    if claimed:
        try:
            export_records.apply_async(args=[member.pk, str(token)], retry=False)
        except (OperationalError, RedisError, OSError):
            MemberFiles.objects.filter(export_id=token).update(export_status="failed")
    return redirect("core:files")


@never_cache
@login_required
def status(request):
    member = get_object_or_404(MemberFiles, owner=request.user)
    if member.export_status == "pending" and (
        member.export_started is None or member.export_started <= timezone.now() - EXPORT_TIMEOUT
    ):
        return JsonResponse({"status": "expired"})
    return JsonResponse({"status": member.export_status})


@never_cache
@login_required
def download(request):
    member = get_object_or_404(MemberFiles, owner=request.user, export_status="ready")
    if not member.csv_key:
        raise Http404
    try:
        storage = storages[settings.CSV_EXPORT_STORAGE]
        return FileResponse(storage.open(member.csv_key), as_attachment=True,
                            filename="tixtar.csv", content_type="text/csv; charset=utf-8")
    except FileNotFoundError:
        raise Http404
