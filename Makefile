# UrbanClime — one command per stage. MODE=sample (default, synthetic, no credentials) or MODE=real.
MODE ?= sample
PY := cd backend && URBANCLIME_MODE=$(MODE) uv run python
API_URL ?= http://localhost:8000

.PHONY: setup data calibrate model all serve serve-api serve-web demo test test-backend test-frontend typecheck e2e fixtures bench lint docker clean

setup:            ## install backend (Python 3.11 via uv) and frontend deps
	cd backend && uv sync
	cd frontend && npm install

data:             ## sample: generate the synthetic city; real: Earth Engine exports to data/cache/real
	$(PY) -m pipeline.data --mode $(MODE)

calibrate:        ## fit class parameters to Landsat LST, then train/evaluate the ML residual layer
	$(PY) -m model.calibrate --mode $(MODE)

model:            ## run the 24 h model for every run date -> data/runs/$(MODE)/<date>/
	$(PY) -m model.run --mode $(MODE)

all: data calibrate model

serve:            ## build missing stages, then API on :8000 and the web app on :5173 (API mode)
	@test -f data/runs/$(MODE)/latest.json || $(MAKE) all MODE=$(MODE)
	$(MAKE) -j2 serve-api serve-web MODE=$(MODE)

serve-api:
	cd backend && URBANCLIME_MODE=$(MODE) uv run uvicorn app.main:app --port 8000

serve-web:
	cd frontend && VITE_API_URL=$(API_URL) npm run dev

demo:             ## frontend only, fully in-browser synthetic demo (no backend)
	cd frontend && npm run dev

test: test-backend test-frontend

test-backend:
	cd backend && uv run pytest --cov --cov-report=term-missing:skip-covered

test-frontend:
	cd frontend && npm test

typecheck:
	cd frontend && npm run typecheck

lint:
	cd backend && uv run ruff check .

e2e:
	cd frontend && npm run build && npm run e2e

fixtures:         ## write API sample responses for the frontend contract tests
	cd backend && URBANCLIME_MODE=sample uv run python -m app.fixtures

bench:            ## NFR-01 / NFR-02 timings in sample mode
	$(PY) -m model.benchmark

docker:
	docker compose up --build

clean:
	rm -rf data/cache data/runs frontend/dist
