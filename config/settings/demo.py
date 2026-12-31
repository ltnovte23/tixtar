"""Local classroom demo with a separate SQLite database and console mail."""

from .dev import *

ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
CSRF_TRUSTED_ORIGINS = []
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "demo.sqlite3",
    }
}
CACHES = {
    name: {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": name}
    for name in ("default", "overview")
}
MEDIA_ROOT = BASE_DIR / "media" / "demo"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": BASE_DIR / "private" / "demo"},
    },
    "local_uploads": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "user_uploads": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
R2_ENABLED = False
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = "tixtar@example.invalid"
ACCOUNT_EMAIL_ORIGIN = "http://127.0.0.1:8000"
CSV_EXPORT_INLINE = True
CSV_EXPORT_STORAGE = "default"
CELERY_TASK_ALWAYS_EAGER = True
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = "cache+memory://"
