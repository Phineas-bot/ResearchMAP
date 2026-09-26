FROM ghcr.io/astral-sh/uv:0.12.17 AS uv

FROM python:3.14-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./

RUN groupadd --system --gid 10001 researchmap \
    && useradd --system --uid 10001 --gid researchmap --home /app researchmap \
    && mkdir -p /var/lib/researchmap/documents /tmp/worker \
    && chown -R researchmap:researchmap /app /var/lib/researchmap /tmp/worker

USER researchmap
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
