FROM ghcr.io/astral-sh/uv:0.12.17 AS uv

FROM python:3.14-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./

# Test image: the locked development toolchain plus tests, used by the integration smoke
# test. It leaves out the model group; tests use a deterministic stand-in embedder.
FROM base AS test
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --group dev --group document-processing --no-install-project
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./
COPY tests ./tests
CMD ["pytest"]

# Hostile document bytes are parsed only here: no application dependencies, secrets,
# network or writable source storage are present in this image's runtime service.
FROM base AS document-parser
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --only-group document-processing --no-install-project
COPY app ./app
RUN groupadd --system --gid 10001 researchmap \
    && useradd --system --uid 10001 --gid researchmap --home /app researchmap \
    && mkdir -p /parser/requests /parser/results /tmp/parser \
    && chown -R researchmap:researchmap /parser /tmp/parser
USER researchmap
CMD ["python", "-m", "app.integrations.document_parser_service"]

# The pinned local embedding model, downloaded and checksum-verified with the standard
# library only. It depends on nothing but the files that pin it, so dependency and code
# changes keep this layer cached.
FROM python:3.14-slim AS model
WORKDIR /build
COPY app/__init__.py ./app/__init__.py
COPY app/intelligence/__init__.py app/intelligence/model.py app/intelligence/fetch_model.py ./app/intelligence/
RUN python -m app.intelligence.fetch_model /opt/models/all-MiniLM-L6-v2

# Worker image: production dependencies plus the model, which the worker runs offline.
FROM base AS worker
# PyTorch alone is about 190 MB. On a slow connection, raise the timeout, for example
# `docker compose build --build-arg UV_HTTP_TIMEOUT=3600 worker`.
ARG UV_HTTP_TIMEOUT=300
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_HTTP_TIMEOUT=${UV_HTTP_TIMEOUT} UV_CONCURRENT_DOWNLOADS=4 \
    uv sync --frozen --no-dev --group intelligence --no-install-project
COPY --from=model /opt/models /opt/models
# Offline, and without progress bars in the worker's JSON logs.
ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_DISABLE_PROGRESS_BARS=1 \
    TQDM_DISABLE=1 \
    HF_HOME=/tmp/huggingface \
    XDG_CACHE_HOME=/tmp/cache \
    OVERLAP_MODEL_DIR=/opt/models/all-MiniLM-L6-v2
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./

# The environment and model stay root-owned and read-only: changing their owner would
# copy more than a gigabyte into another layer. Only the worker's own paths are writable.
RUN groupadd --system --gid 10001 researchmap \
    && useradd --system --uid 10001 --gid researchmap --home /app researchmap \
    && mkdir -p /var/lib/researchmap/documents /parser/requests /parser/results /tmp/worker \
    && chown -R researchmap:researchmap /var/lib/researchmap /parser /tmp/worker

USER researchmap
CMD ["python", "-m", "app.worker"]

# Runtime image (default target), which the API runs: production dependencies and the
# same pinned model as the worker, so search embeds queries offline (RM-096). The install
# step matches the worker's, so the two images share its cached layer.
FROM base AS runtime
ARG UV_HTTP_TIMEOUT=300
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_HTTP_TIMEOUT=${UV_HTTP_TIMEOUT} UV_CONCURRENT_DOWNLOADS=4 \
    uv sync --frozen --no-dev --group intelligence --no-install-project
COPY --from=model /opt/models /opt/models
ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_DISABLE_PROGRESS_BARS=1 \
    TQDM_DISABLE=1 \
    HF_HOME=/tmp/huggingface \
    XDG_CACHE_HOME=/tmp/cache \
    OVERLAP_MODEL_DIR=/opt/models/all-MiniLM-L6-v2
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./

# As in the worker, the environment and model stay root-owned and read-only.
RUN groupadd --system --gid 10001 researchmap \
    && useradd --system --uid 10001 --gid researchmap --home /app researchmap \
    && mkdir -p /var/lib/researchmap/documents /tmp/worker \
    && chown -R researchmap:researchmap /var/lib/researchmap /tmp/worker

USER researchmap
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
