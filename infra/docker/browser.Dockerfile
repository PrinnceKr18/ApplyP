# Browser worker: runs the form-filling agent in a real Chromium on a virtual display (Xvfb),
# so the user can watch and take over through the live view (x11vnc + noVNC/websockify).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    DISPLAY=:99

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        xvfb x11vnc novnc websockify fonts-dejavu-core fonts-noto-core procps libatomic1 \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system applyp && useradd --system --gid applyp --home /app applyp

# Chromium first, in its own layer, so changing the app code does not download it again.
COPY backend/pyproject.toml ./
RUN pip install "$(grep -o '"playwright[^"]*"' pyproject.toml | tr -d '"')" \
    && python -m playwright install --with-deps chromium \
    && chmod -R a+rX /ms-playwright
COPY backend/app ./app
RUN pip install .

COPY config ./config
COPY infra/docker/browser-entrypoint.sh /usr/local/bin/browser-entrypoint
RUN chmod +x /usr/local/bin/browser-entrypoint \
    && mkdir -p /app/storage /app/run && chown applyp:applyp /app/storage /app/run \
    && mkdir -p /tmp/.X11-unix && chmod 1777 /tmp/.X11-unix

# A headed Chromium needs a writable home (profile and crash-reporter files); /app is read-only.
ENV HOME=/app/run
USER applyp
ENTRYPOINT ["browser-entrypoint"]
# One long-lived agent process: it keeps a browser open while a run waits for you.
CMD ["python", "-m", "app.browser.service"]
