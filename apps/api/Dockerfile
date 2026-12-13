FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# The API image installs test/lint tools only when INSTALL_DEV=true (docker-compose
# sets it for the api service; the worker stays runtime-only).
ARG INSTALL_DEV=false

# Install dependencies before the rest of the source so rebuilds are cheap.
# requirements.lock pins every runtime and development dependency; pip uses it
# as a constraint file so the image matches the versions tested in CI.
COPY pyproject.toml requirements.lock ./
COPY app ./app
RUN pip install --upgrade pip \
    && if [ "$INSTALL_DEV" = "true" ]; then pip install -c requirements.lock -e ".[dev]"; else pip install -c requirements.lock .; fi

COPY . .

RUN useradd --create-home --uid 1000 appuser \
    && mkdir -p /app/var/storage \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
