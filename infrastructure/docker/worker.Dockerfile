# One image per simulation engine, so each has only its own dependencies.
FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
WORKDIR /srv
ARG ENGINE
ENV ENGINE=$ENGINE UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH=/srv/.venv/bin:$PATH PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --group $ENGINE --no-cache
COPY app app
COPY worker worker
RUN useradd --system --no-create-home worker
USER worker
CMD ["sh", "-c", "exec python -m worker $ENGINE"]
