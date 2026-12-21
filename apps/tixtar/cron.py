import logging
from secrets import compare_digest

from django.conf import settings
from django.db import close_old_connections
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .tasks import dispatch_reminders

logger = logging.getLogger(__name__)


@csrf_exempt
@never_cache
@require_POST
def run_reminders(request):
    expected = getattr(settings, "TIXTAR_CRON_SECRET", "")
    provided = request.headers.get("Authorization", "")

    if not expected:
        return JsonResponse(
            {"ok": False, "error": "cron_not_configured"},
            status=503,
        )

    if not compare_digest(
        provided.encode("utf-8"),
        f"Bearer {expected}".encode("utf-8"),
    ):
        return JsonResponse(
            {"ok": False, "error": "unauthorized"},
            status=401,
        )

    try:
        close_old_connections()

        dispatch_reminders.run()

        logger.info("Tixtar reminder dispatch completed")

        return JsonResponse({
            "ok": True,
            "task": "dispatch_reminders",
            "executed_at": timezone.now().isoformat(),
        })

    except Exception:
        logger.exception("Tixtar reminder dispatch failed")

        return JsonResponse(
            {"ok": False, "error": "dispatch_failed"},
            status=500,
        )

    finally:
        close_old_connections()
