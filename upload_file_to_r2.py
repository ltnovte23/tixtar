"""Manually upload one explicitly selected file to the configured private bucket."""
import argparse
from pathlib import Path
from uuid import uuid4

from config import celery_app
import django
from django.conf import settings
from django.core.files import File
from django.core.files.storage import storages


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    django.setup()
    if not settings.R2_ENABLED:
        parser.error("R2 尚未設定，請參考 .env.example。")
    with args.file.open("rb") as stream:
        key = storages["user_uploads"].save(
            f"manual-uploads/{uuid4().hex}-{args.file.name}", File(stream)
        )
    print(key)


if __name__ == "__main__":
    main()
