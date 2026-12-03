# Build from the repo root: docker build -f examples/checkout-demo/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

COPY packages/blackbox-sdk /opt/blackbox-sdk
# pytest: the same image runs as replay-sandbox (`python -m replay`).
RUN pip install /opt/blackbox-sdk fastapi uvicorn pydantic-settings "pytest>=8,<9"

WORKDIR /app
COPY examples/checkout-demo/ /app/
# No __init__.py: /app/api is a namespace package, so this imports stdlib only.
COPY services/api/api/checkout_v1.py /app/api/checkout_v1.py

# SQLite fixture DB lives inside this container only (never a volume shared with db).
RUN useradd --create-home --uid 10001 demo \
    && mkdir -p /replay/inbox /replay/outbox \
    && chown 10001:10001 /replay/inbox /replay/outbox
USER demo

EXPOSE 8001
CMD ["uvicorn", "app:create_app_from_env", "--factory", "--host", "0.0.0.0", "--port", "8001"]
