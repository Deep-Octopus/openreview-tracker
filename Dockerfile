FROM --platform=$BUILDPLATFORM node:22-alpine AS ui-builder
WORKDIR /ui
COPY monitor-ui/package.json monitor-ui/package-lock.json ./
RUN npm ci
COPY monitor-ui/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.9.7 AS uv

FROM python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy TZ=Asia/Shanghai
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/app ./app
COPY --from=ui-builder /backend/app/static/monitor ./app/static/monitor
RUN useradd --uid 10001 --create-home monitor && mkdir /data && chown monitor:monitor /data
USER monitor
EXPOSE 8000
CMD ["sh", "-c", "exec /app/.venv/bin/python -m uvicorn app.monitor_web:app --host 0.0.0.0 --port \"${PORT:-8000}\" --proxy-headers"]
