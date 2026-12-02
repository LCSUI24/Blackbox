# Build from the repo root: docker build -f examples/checkout-demo/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

COPY packages/blackbox-sdk /opt/blackbox-sdk
RUN pip install /opt/blackbox-sdk fastapi uvicorn pydantic-settings

WORKDIR /app
COPY examples/checkout-demo/ /app/

# SQLite fixture DB lives inside this container only (never a volume shared with db).
RUN useradd --create-home --uid 10001 demo
USER demo

EXPOSE 8001
CMD ["uvicorn", "app:create_app_from_env", "--factory", "--host", "0.0.0.0", "--port", "8001"]
