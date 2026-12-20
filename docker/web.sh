#!/bin/sh
set -eu
python manage.py migrate --noinput
python manage.py shell -c 'from django.contrib.sites.models import Site; from django.conf import settings; Site.objects.filter(pk=settings.SITE_ID, domain="example.com").update(domain=settings.ALLOWED_HOSTS[0], name="Tixtar")'
python manage.py collectstatic --noinput
if [ "${1:-}" = development ]; then
    exec python manage.py runserver 0.0.0.0:8000
fi
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 2 --timeout 60
