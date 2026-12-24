FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
WORKDIR /srv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH=/srv/.venv/bin:$PATH PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
COPY alembic.ini ./
COPY migrations migrations
COPY app app
RUN useradd --system --no-create-home api
USER api
EXPOSE 8000
# Only nginx can reach this port, and nginx sets the client address itself, so forwarded headers are trusted.
CMD ["sh", "-c", "alembic upgrade head && python -m app.cli init-storage && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*' --no-access-log"]
