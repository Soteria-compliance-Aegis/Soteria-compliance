# syntax=docker/dockerfile:1

# ---- Build the React workspace -------------------------------------------- #
FROM node:22-alpine AS web
WORKDIR /web

# Lockfile-only install keeps the image reproducible.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .
# Vite inlines this at build time, so it must arrive as a build argument.
ARG VITE_AEGIS_API_KEY=""
ENV VITE_AEGIS_API_KEY=$VITE_AEGIS_API_KEY
RUN npm run build

# ---- Runtime --------------------------------------------------------------- #
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # Compose runs with a read-only rootfs and a writable /tmp; Fontconfig
    # needs a writable cache or every WeasyPrint render logs a warning.
    XDG_CACHE_HOME=/tmp/.cache

WORKDIR /app

# A fixed non-root uid/gid keeps volume ownership predictable on the host.
RUN groupadd --system --gid 10001 aegis \
    && useradd --system --uid 10001 --gid aegis --home-dir /app --shell /usr/sbin/nologin aegis

# WeasyPrint renders the PDF deliverable through Pango/HarfBuzz, so the slim
# runtime needs the native libraries plus a font family. Installing them before
# pip keeps libffi available for cffi; --no-install-recommends and removing the
# apt lists in the same layer keep the image lean.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpango-1.0-0 \
        libpangoft2-1.0-0 \
        libharfbuzz0b \
        libharfbuzz-subset0 \
        libffi-dev \
        libglib2.0-0 \
        libjpeg62-turbo \
        libopenjp2-7 \
        fonts-dejavu-core \
        fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=aegis:aegis ./*.py ./
# The shared teaser service the server and CLI import at startup.
COPY --chown=aegis:aegis ./app ./app
COPY --chown=aegis:aegis --from=web /web/dist ./dist

RUN mkdir -p /app/data && chown -R aegis:aegis /app/data

USER aegis

# The container binds all interfaces so the Compose port mapping can reach it;
# Compose publishes that port on 127.0.0.1 only, and the app sits on an internal
# network. Direct `docker run` should pass -p 127.0.0.1:8000:8000.
ENV AEGIS_ENV=prod \
    AEGIS_HOST=0.0.0.0 \
    AEGIS_PORT=8000 \
    AEGIS_DB=/app/data/aegis.db

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3).status == 200 else 1)"

# `python server.py` honours --host/--port from the environment above.
CMD ["python", "server.py"]
