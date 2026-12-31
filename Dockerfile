FROM node:24-bookworm-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/index.html frontend/tsconfig.json ./
COPY frontend/src/ ./src/
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.11.21 AS uv
FROM python:3.13-slim-bookworm
COPY --from=uv /uv /usr/local/bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
ENV PATH="/app/backend/.venv/bin:$PATH"
ENV SYNAPSE_MODELS=/app/models
COPY backend/synapse/embedding.py /tmp/embedding.py
RUN python /tmp/embedding.py && chmod -R a+rX /app/models
COPY backend/alembic.ini ./
COPY backend/synapse/ ./synapse/
COPY backend/migrations/ ./migrations/
COPY datasets/ /app/datasets/
COPY --from=web /web/dist /app/frontend/dist
USER 10001:10001
CMD ["uvicorn", "synapse.api:create_app", "--factory", "--no-access-log", "--host", "0.0.0.0", "--port", "8010"]
