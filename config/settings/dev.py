from .base import *

DEBUG = os.getenv("DJANGO_TRUST_PROXY") != "1"
CSV_EXPORT_INLINE = os.getenv("TIXTAR_CSV_EXPORT_INLINE", "1") == "1"

STORAGES = {
    **STORAGES,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
WHITENOISE_USE_FINDERS = True

ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"] + [
    host.strip() for host in os.getenv("DJANGO_ALLOWED_HOSTS", "").split(",")
    if host.strip()
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

if os.getenv("TIXTAR_DEV_CONTAINER") == "1":
    DATABASES["default"]["NAME"] = BASE_DIR / "private" / "dev.sqlite3"
    CELERY_TASK_ALWAYS_EAGER = True
    CELERY_BROKER_URL = "memory://"
    CELERY_RESULT_BACKEND = "cache+memory://"
