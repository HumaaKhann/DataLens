# DataLens Frontend Workbench

- **Status:** Phase 8 Implemented (Tasks `8.1–8.9` Pending Independent Acceptance).
- **Role:** Interactive commercial and customer intelligence UI consuming the typed FastAPI + Pydantic backend API (see [Phase 8 Batch 1 Architecture](../docs/architecture/phase8_batch1_frontend.md) and [Phase 8 Batch 2 Architecture](../docs/architecture/phase8_batch2_frontend.md)).

## Local Development Against FastAPI

1. **Start the read-only FastAPI backend** from the repository root:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

2. **Configure optional frontend environment override** (`frontend/.env.local`):

```powershell
Copy-Item frontend\.env.example frontend\.env.local
# Default: VITE_API_BASE_URL=http://127.0.0.1:8000
```

3. **Install dependencies and run the Vite dev server** from `frontend/`:

```powershell
cd frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`. Default FastAPI `DATALENS_CORS_ORIGINS` already allows `http://127.0.0.1:5173` and `http://localhost:5173`.

## Routes Implemented (Tasks 8.1–8.9)

- `/` — **Executive Overview** (`GET /api/v1/overview`)
- `/revenue` — **Revenue & Seasonality Explorer** (`GET /api/v1/revenue/timeseries`, `GET /api/v1/revenue/seasonality`)
- `/cohorts` — **Cohort Retention Explorer** (`GET /api/v1/cohorts/retention`, `GET /api/v1/cohorts/monthly-retention`, `GET /api/v1/cohorts/{cohort_year_month}`)
- `/customers` — **Customers & RFM** (`GET /api/v1/customers`, `GET /api/v1/customers/{customer_id}`, `GET /api/v1/rfm/summary`)
- `/products` — **Products & Returns Explorer** (`GET /api/v1/products`, `GET /api/v1/products/returns/summary`, `GET /api/v1/products/{stock_code}`)
- `/segments` — **Segments & Retention Watchlist** (`GET /api/v1/segments/schema`, `POST /api/v1/segments/query`, `GET /api/v1/rfm/summary`)

## Verification Scripts

- `npm run typecheck` — Strict TypeScript project check (`tsc -b --noEmit`).
- `npm run lint` — ESLint across TypeScript, React Hooks, and Vite rules (`eslint .`).
- `npm test` — Offline unit, URL-state, rule-validation & Vite SSR component test suites (`node --test tests/*.test.mjs`).
- `npm run format:check` — Prettier formatting check (`src/types/api.ts` excluded via `.prettierignore` to preserve `backend.app.codegen` parity).
- `npm run build` — Strict TypeScript build (`tsc -b`) and Vite production bundle (`dist/`).
