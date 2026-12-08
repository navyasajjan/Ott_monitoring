# OTT monitor: Chrome (with Widevine DRM) on Xvfb, PulseAudio null sink, ffmpeg; the dashboard and the worker.
# Build:  docker build -t ott-monitor-poc .        Deploy: docker compose --profile deploy up -d --build (D-99)
# One-off check: see README "Commands" (needs --shm-size=1g and the runs/ + secrets/ volumes)

# The dashboard's React UI, built here so the image does not depend on a dist/ folder on the build machine.
FROM node:22-slim AS web
WORKDIR /web
COPY dashboard/web/package.json dashboard/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY dashboard/web/ ./
RUN npm run build

FROM mcr.microsoft.com/playwright/python:v1.49.1-noble

RUN apt-get update \
 && apt-get install -y --no-install-recommends xvfb pulseaudio ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt

# Google Chrome stable, not the bundled Chromium: Chromium has no Widevine, so DRM streams fail.
# The base image has no playwright command; it comes with the pip install above.
RUN python -m playwright install chrome
COPY *.py targets.yaml app_map.yaml entrypoint.sh ./
COPY monitor ./monitor
COPY migrations ./migrations
COPY tests ./tests
COPY dashboard/api.py ./dashboard/api.py
COPY --from=web /web/dist ./dashboard/web/dist
RUN chmod 755 entrypoint.sh && mkdir -p runs secrets && chown -R pwuser:pwuser /app

USER pwuser
ENTRYPOINT ["./entrypoint.sh"]
CMD ["python", "check.py"]
