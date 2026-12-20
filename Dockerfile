FROM ghcr.io/astral-sh/uv:0.9.18 AS uv
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
WORKDIR /app

FROM base AS dependencies
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache

FROM base AS runtime
RUN useradd --create-home --uid 10001 tixtar && mkdir media private staticfiles && chown tixtar:tixtar media private staticfiles
COPY --from=dependencies /app/.venv /app/.venv
COPY apps apps
COPY config config
COPY templates templates
COPY manage.py .
COPY docker docker
USER tixtar
EXPOSE 8000
HEALTHCHECK --start-period=45s --interval=15s --timeout=5s CMD ["python", "docker/health.py"]

FROM runtime AS development
ENV DJANGO_SETTINGS_MODULE=config.settings.dev TIXTAR_DEV_CONTAINER=1
CMD ["sh", "docker/web.sh", "development"]

FROM runtime AS production
ENV DJANGO_SETTINGS_MODULE=config.settings.prod
CMD ["sh", "docker/web.sh"]
