from django.apps import AppConfig


class TixtarConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.tixtar"
    verbose_name = "近期演唱會與活動"

    def ready(self):
        from . import overview_cache  # Register list invalidation signals.
