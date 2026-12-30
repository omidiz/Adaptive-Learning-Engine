FROM node:22-slim AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv
WORKDIR /app
ENV UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH" ALE_STATIC_DIR=/app/static
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY alembic.ini ./
COPY backend/ backend/
RUN uv sync --locked --no-dev
COPY --from=frontend /frontend/dist static/
RUN useradd --system ale
USER ale
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn ale.api.app:app --host 0.0.0.0 --port 8000"]
