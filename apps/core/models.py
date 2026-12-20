from django.conf import settings
from django.db import models

class MemberFiles(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    image_key = models.CharField(max_length=160, blank=True)
    image_on_r2 = models.BooleanField(default=False)
    export_id = models.UUIDField(null=True)
    export_status = models.CharField(max_length=16, default="idle")
    export_started = models.DateTimeField(null=True)
    csv_key = models.CharField(max_length=160, blank=True)
