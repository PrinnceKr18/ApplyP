# Backend image, shared by the api, worker and beat services.
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/app/.models/huggingface \
    HF_HUB_DISABLE_TELEMETRY=1

WORKDIR /app

# DejaVu: a Unicode font for rendered resumes and cover letters (₹, curly quotes, accents).
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system applyp && useradd --system --gid applyp --home /app applyp

COPY backend/pyproject.toml ./
COPY backend/app ./app
RUN pip install .

COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY config ./config

RUN mkdir -p /app/storage /app/.models && chown applyp:applyp /app/storage /app/.models
USER applyp
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
