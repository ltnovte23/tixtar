import json
from functools import lru_cache
from pathlib import Path

from django.core.files.storage import storages
from django.http import FileResponse, Http404
from django.views.decorators.http import require_GET


CATALOG_PATH = Path(__file__).with_name("photo_credits.json")


@lru_cache(maxsize=1)
def _load_catalog(modified):
    return json.loads(CATALOG_PATH.read_text(encoding="utf8"))


def photo_credit_for(identifier):
    # A catalog refresh should not require restarting every web worker.
    return _load_catalog(CATALOG_PATH.stat().st_mtime_ns).get(identifier)


@require_GET
def portrait(request, identifier):
    if not photo_credit_for(identifier):
        raise Http404
    try:
        image = storages["local_uploads"].open(f"posters/{identifier}.jpg")
    except FileNotFoundError:
        raise Http404
    response = FileResponse(image, content_type="image/jpeg")
    response["Cache-Control"] = "public, max-age=86400"
    return response
