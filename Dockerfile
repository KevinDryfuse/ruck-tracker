FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

RUN pip install --no-cache-dir uv

# Install the dependencies first. Docker keeps this layer until the lock file changes.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

EXPOSE 8200

# Bring the database up to date. Hide the start and the end of each saved route. Then start the server.
CMD ["sh", "-c", "alembic upgrade head && python -m app.places && uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8200 --proxy-headers --forwarded-allow-ips='*'"]
