# One image per simulation engine, so each has only its own dependencies.
ARG BASE=python:3.13-slim

FROM python:3.13-slim AS download
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates
COPY --from=infrastructure energyplus.sh /
RUN sh /energyplus.sh /opt/energyplus

# The base for the energy engine. The last line fails the build if a library is missing.
FROM python:3.13-slim AS energyplus
RUN apt-get update && apt-get install -y --no-install-recommends libx11-6 && rm -rf /var/lib/apt/lists/*
COPY --from=download /opt/energyplus /opt/energyplus
RUN /opt/energyplus/energyplus --version

# The base for engines that read maps with GDAL, such as the city engine.
FROM python:3.13-slim AS maps
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 && rm -rf /var/lib/apt/lists/*

# The base for the outdoor engine. SOLWEIG has its own licence and environment, and is only started as a program.
FROM maps AS solweig
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
COPY --from=solweig-runner pyproject.toml uv.lock run.py LICENSE README.md /opt/solweig/
RUN cd /opt/solweig && UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy uv sync --frozen --no-cache
RUN /opt/solweig/.venv/bin/python -c "import solweig"

FROM $BASE
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
WORKDIR /srv
ARG ENGINE
ENV ENGINE=$ENGINE UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH=/srv/.venv/bin:$PATH PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --group $ENGINE --no-cache
COPY app app
COPY worker worker
RUN python -c "import worker.engines.$ENGINE"  # a missing library stops the build, not a customer
RUN useradd --system --no-create-home worker
USER worker
CMD ["sh", "-c", "exec python -m worker $ENGINE"]
