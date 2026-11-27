# UrbanClime demo image: built frontend served by the FastAPI backend on :8000.
# The sample-mode pipeline (synthetic city -> calibration -> model) runs at build time, so the container
# starts instantly. No credentials are ever copied in (.env and data/ are excluded by .dockerignore).

FROM node:26-slim AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
ENV VITE_API_URL=/
RUN npm run build

FROM python:3.11-slim AS app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 git && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/local/bin/python3.11 UV_LINK_MODE=copy
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
RUN uv sync --frozen --no-dev
WORKDIR /app
COPY config.yaml ./
COPY backend/ backend/
COPY --from=web /app/frontend/dist frontend/dist
ENV PATH="/app/backend/.venv/bin:$PATH" URBANCLIME_MODE=sample PYTHONUNBUFFERED=1
WORKDIR /app/backend
RUN python -m pipeline.data --mode sample \
 && python -m model.calibrate --mode sample --max-iter 6 \
 && python -m model.run --mode sample
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
