# Build from the repo root: docker build -f services/api/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY packages/blackbox-sdk /src/blackbox-sdk
COPY services/api /app
# SDK first so the API's plain `blackbox-sdk` dependency is already satisfied.
RUN pip install /src/blackbox-sdk && pip install /app

RUN useradd --uid 10001 --no-create-home app \
    && mkdir -p /replay/inbox /replay/outbox \
    && chown 10001:10001 /replay/inbox /replay/outbox
USER app

EXPOSE 8000
# Compose overrides this to run `alembic upgrade head` first once alembic exists.
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
