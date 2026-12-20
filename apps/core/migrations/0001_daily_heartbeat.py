from django.db import migrations


def create_heartbeat(apps, schema_editor):
    db = schema_editor.connection.alias
    schedules = apps.get_model("django_celery_beat", "CrontabSchedule").objects.using(db)
    tasks = apps.get_model("django_celery_beat", "PeriodicTask").objects.using(db)
    schedule, _ = schedules.get_or_create(
        minute="0", hour="9", day_of_week="*", day_of_month="*", month_of_year="*",
        timezone="Asia/Taipei",
    )
    tasks.get_or_create(
        name="tixtar-daily-heartbeat",
        defaults={"task": "apps.core.tasks.log_beat_heartbeat", "crontab": schedule},
    )


class Migration(migrations.Migration):
    initial = True
    dependencies = [("django_celery_beat", "0019_alter_periodictasks_options")]
    operations = [migrations.RunPython(create_heartbeat, migrations.RunPython.noop)]
