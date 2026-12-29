#   docker build --target server .       the server and the worker
#   docker build --target assistant .    the assistant
FROM python:3.15-slim AS python
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1 PATH=/venv/bin:$PATH \
    UV_PROJECT_ENVIRONMENT=/venv
RUN useradd --system --uid 10001 deriba

FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
RUN npm run build

FROM python AS assistant
WORKDIR /app/assistant
COPY assistant/pyproject.toml assistant/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY assistant/deriba_assistant ./deriba_assistant
USER deriba
EXPOSE 8001
CMD ["uvicorn", "deriba_assistant.main:app", "--host", "0.0.0.0", "--port", "8001", "--no-access-log"]

FROM python AS server
WORKDIR /app/server
COPY server/pyproject.toml server/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
# The brackets prevent an error if the folder does not exist (docs/RUNNING.md).
COPY download[s] /app/downloads
COPY --from=web /web/out /app/web/out
COPY server ./
RUN DERIBA_LOCAL=1 python manage.py collectstatic --noinput
USER deriba
EXPOSE 8000
# An access log would contain the codes in the addresses.
CMD ["uvicorn", "deriba.asgi:application", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--no-access-log"]
