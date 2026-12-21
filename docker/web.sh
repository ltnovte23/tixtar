#!/bin/sh
set -eu

echo "=== Running database migrations ==="
python manage.py migrate --noinput

echo "=== Configuring Django Site ==="
python manage.py shell -c 'from django.contrib.sites.models import Site; from django.conf import settings; Site.objects.filter(pk=settings.SITE_ID, domain="example.com").update(domain=settings.ALLOWED_HOSTS[0], name="Tixtar")'

echo "=== Collecting static files ==="
python manage.py collectstatic --noinput

if [ "${1:-}" = development ]; then
    exec python manage.py runserver 0.0.0.0:8000
fi

echo "=== Starting Gunicorn ==="
exec gunicorn config.wsgi:application \
    --bind "0.0.0.0:${PORT:-8000}" \
    --workers "${WEB_CONCURRENCY:-1}" \
    --timeout 60 \
    --access-logfile - \
    --error-logfile -
