# DataLens Frontend

React 19 + TypeScript 6 single-page analytics interface built with Vite 8, consuming the typed FastAPI OpenAPI contracts in [`src/types/api.ts`](./src/types/api.ts).

## Local Development Against FastAPI

1. **Start the read-only FastAPI backend** from the repository root (`DataLens\`):
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
   ```
2. **Optional environment override** (`frontend/.env.local`):
   ```powershell
   Copy-Item frontend\.env.example frontend\.env.local
   # Local dev default: VITE_API_BASE_URL=http://127.0.0.1:8000
   # Same-origin Nginx reverse-proxy builds: VITE_API_BASE_URL=/
   ```
3. **Install dependencies and start Vite** from `frontend/`:
   ```powershell
   cd frontend
   npm ci
   npm run dev
   ```
   Open `http://127.0.0.1:5173`. Default FastAPI `DATALENS_CORS_ORIGINS` allows `http://127.0.0.1:5173` and `http://localhost:5173`.

## Active Workbench Views & API Docs

- `/` — **Executive Overview** (`GET /api/v1/overview`)
- `/revenue` — **Revenue & Seasonality Explorer** (`GET /api/v1/revenue/timeseries`, `GET /api/v1/revenue/seasonality`)
- `/cohorts` — **Cohort Retention Explorer** (`GET /api/v1/cohorts/retention`, `GET /api/v1/cohorts/monthly-retention`, `GET /api/v1/cohorts/{cohort_year_month}`)
- `/products` — **Products & Returns Explorer** (`GET /api/v1/products`, `GET /api/v1/products/returns/summary`, `GET /api/v1/products/{stock_code}`)
- API documentation — Swagger UI at `http://127.0.0.1:8000/docs`, ReDoc at `http://127.0.0.1:8000/redoc`, and OpenAPI JSON at `http://127.0.0.1:8000/openapi.json`

Customer, RFM, Segment Builder, and Retention Watchlist UI/API surfaces have been retired. Their DuckDB marts and pipeline outputs remain intact.

Architecture notes: [phase8_batch1_frontend.md](../docs/architecture/phase8_batch1_frontend.md) and [phase8_batch2_frontend.md](../docs/architecture/phase8_batch2_frontend.md). Batch 2 notes record the former implementation and are not a list of active screens.

## Quality & Build Scripts (run from `frontend/`)

- `npm run format:check` — Prettier formatting check (`src/types/api.ts` excluded via `.prettierignore` to match `backend.app.codegen` output)
- `npm run lint` — ESLint across TypeScript, React Hooks, and Vite rules (`eslint .`)
- `npm run typecheck` — Strict TypeScript check (`tsc -b --noEmit`)
- `npm test` — Offline unit, URL-state, rule-validation & Vite SSR component/integration tests (`node --test tests/*.test.mjs`)
- `npm run build` — Production TypeScript compile and Vite bundle (`dist/`)
