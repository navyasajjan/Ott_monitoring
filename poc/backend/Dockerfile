# OTT monitor backend: Chrome (with Widevine DRM) on Xvfb, PulseAudio null sink, ffmpeg; the API and the worker.
# Build (from poc/backend/):  docker build -t ott-monitor-poc .     Compose: docker compose --profile deploy up -d --build (D-99)
# One-off check: see README "Commands" (needs --shm-size=1g and the runs/ + secrets/ volumes)
# The UI is not in this image: it lives in poc/frontend/ and is built and served on its own (D-101).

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
COPY entrypoint.sh ./
COPY config ./config
COPY monitor ./monitor
COPY api ./api
COPY migrations ./migrations
COPY tests ./tests
RUN chmod 755 entrypoint.sh && mkdir -p runs secrets && chown -R pwuser:pwuser /app

USER pwuser
ENTRYPOINT ["./entrypoint.sh"]
CMD ["python", "-m", "monitor.cli.check"]
