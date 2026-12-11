ARG PYTHON_IMAGE=python:3.12-slim

# --- build: resolve dependencies into a virtualenv with uv -------------------
FROM ${PYTHON_IMAGE} AS builder
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY README.md ./
COPY tag_hub ./tag_hub
RUN uv sync --locked --no-dev --no-editable

# --- runtime -----------------------------------------------------------------
FROM ${PYTHON_IMAGE}

COPY --from=builder /app/.venv /app/.venv
COPY config/tags.example.yaml /app/tags.example.yaml

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    TAGS_FILE=/config/tags.yaml \
    DB_PATH=/data/tag-hub.db

# 99:100 is nobody:users on Unraid.
RUN mkdir -p /data /config && chown 99:100 /data /config
USER 99:100
WORKDIR /data
VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=4)"]

CMD ["uvicorn", "tag_hub.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080"]
