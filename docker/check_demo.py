"""Run inside the web container. Never print settings or signed URLs."""
from html.parser import HTMLParser
from http.client import HTTPConnection
from uuid import uuid4

import django

django.setup()

from allauth.socialaccount.models import SocialApp
from django.conf import settings
from django.contrib.sites.models import Site
from django.core.cache import caches
from django.db import connection
from django_celery_beat.models import PeriodicTask


class Styles(HTMLParser):
    href = None

    def handle_starttag(self, tag, attrs):
        url = dict(attrs).get("href") or ""
        if tag == "link" and url.startswith("/static/") and ".css" in url:
            self.href = url


def fetch(path, mime):
    conn = HTTPConnection("localhost", 8000, timeout=6)
    try:
        conn.request("GET", path, headers={"Host": host, "X-Forwarded-Proto": "https"})
        response = conn.getresponse()
        data = response.read()
        if response.status != 200 or response.headers.get_content_type() != mime or not data:
            raise SystemExit(f"{path}: unexpected response ({response.status})")
        print(path, response.status)
        return data
    finally:
        conn.close()


if __name__ == "__main__":
    site = Site.objects.get_current()
    host = settings.ALLOWED_HOSTS[0]
    if site.domain != host or f"https://{host}" not in settings.CSRF_TRUSTED_ORIGINS:
        raise SystemExit("Check Site domain and CSRF trusted origins")
    print("Site", host, "Google apps", SocialApp.objects.filter(sites=site, provider="google").count())
    if connection.vendor != "postgresql" or settings.DEBUG:
        raise SystemExit("Expected PostgreSQL and DEBUG=False")
    styles = Styles()
    styles.feed(fetch("/", "text/html").decode())
    fetch("/accounts/login/", "text/html")
    if not styles.href:
        raise SystemExit("No stylesheet on home page")
    fetch(styles.href, "text/css")
    cache = caches["overview"]
    key = "demo-check-" + uuid4().hex
    if not settings.CACHES["overview"]["BACKEND"].endswith(".RedisCache"):
        raise SystemExit("Redis cache missing")
    cache.set(key, "ok", 30)
    if cache.get(key) != "ok":
        raise SystemExit("Redis read failed")
    cache.delete(key)
    print("PostgreSQL and Redis OK")
    for name in settings.CELERY_BEAT_SCHEDULE:
        if not PeriodicTask.objects.filter(name=name, enabled=True).exists():
            raise SystemExit(f"Beat schedule not ready: {name}")
    print("Beat schedules registered")
