# syntax=docker/dockerfile:1

# ---- Stage 1: build the React SPA ----
FROM node:22-alpine AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- Stage 2: Django + gunicorn, serving the SPA through WhiteNoise ----
FROM python:3.12-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    FRONTEND_DIST=/app/frontend/dist \
    DJANGO_DEBUG=0 \
    PORT=8000

RUN useradd --create-home --uid 10001 haulsafe
WORKDIR /app/backend

COPY backend/requirements.txt ./
RUN pip install -r requirements.txt

COPY backend/ ./
COPY --from=frontend /build/frontend/dist /app/frontend/dist

# Django file cache + SQLite live here; this path is the compose volume mount.
# (No collectstatic step: the app has no STATIC_ROOT. WhiteNoise serves the built SPA directly via FRONTEND_DIST.)
RUN mkdir -p /app/backend/.cache && chown -R haulsafe:haulsafe /app/backend/.cache
USER haulsafe

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s%s/api/health' % (os.environ.get('PORT','8000'), os.environ.get('URL_PREFIX','').rstrip('/')), timeout=4)" || exit 1

CMD ["sh", "-c", "exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT} --workers 3 --threads 4 --timeout 60 --access-logfile -"]
