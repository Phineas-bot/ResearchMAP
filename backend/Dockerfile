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

# Optional verified model sources to copy instead of downloading, laid out as
# <model>/<path>: `docker build --build-context model-sources=<dir>`, or
# `additional_contexts` in a Compose override. Empty by default, so nothing is seeded.
FROM scratch AS model-sources

# The pinned local models (ADR-018): BGE-M3 and the BGE reranker as int8 ONNX files, and
# the entailment model as its fp32 export. Sources are fetched into a cache mount, so an
# interrupted 5.2 GB download resumes on the next build, then checksum-verified, built
# (the reranker and entailment model are exported first) and checked against the pinned
# output checksums. Only /opt/models leaves this stage.
FROM base AS model
ARG UV_HTTP_TIMEOUT=300
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_HTTP_TIMEOUT=${UV_HTTP_TIMEOUT} UV_CONCURRENT_DOWNLOADS=4 \
    uv sync --frozen --no-dev --only-group model-build --no-install-project
COPY app/__init__.py ./app/__init__.py
COPY app/intelligence/__init__.py app/intelligence/model.py app/intelligence/fetch_model.py app/intelligence/build_models.py ./app/intelligence/
RUN --mount=type=cache,target=/downloads \
    --mount=type=bind,from=model-sources,target=/seed \
    python -m app.intelligence.fetch_model /downloads --seed /seed \
    && python -m app.intelligence.build_models /downloads /opt/models

# Worker image: production dependencies plus the models, which the worker runs offline.
FROM base AS worker
ARG UV_HTTP_TIMEOUT=300
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_HTTP_TIMEOUT=${UV_HTTP_TIMEOUT} UV_CONCURRENT_DOWNLOADS=4 \
    uv sync --frozen --no-dev --group intelligence --no-install-project
COPY --from=model /opt/models /opt/models
ENV OVERLAP_MODEL_DIR=/opt/models/bge-m3 \
    RERANKER_MODEL_DIR=/opt/models/bge-reranker-v2-m3 \
    ENTAILMENT_MODEL_DIR=/opt/models/mdeberta-xnli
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
# same pinned models as the worker, so search embeds queries offline (RM-096, ADR-018).
# The install step matches the worker's, so the two images share its cached layer.
FROM base AS runtime
ARG UV_HTTP_TIMEOUT=300
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_HTTP_TIMEOUT=${UV_HTTP_TIMEOUT} UV_CONCURRENT_DOWNLOADS=4 \
    uv sync --frozen --no-dev --group intelligence --no-install-project
COPY --from=model /opt/models /opt/models
ENV OVERLAP_MODEL_DIR=/opt/models/bge-m3 \
    RERANKER_MODEL_DIR=/opt/models/bge-reranker-v2-m3 \
    ENTAILMENT_MODEL_DIR=/opt/models/mdeberta-xnli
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
