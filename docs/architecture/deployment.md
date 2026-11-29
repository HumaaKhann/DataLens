# DataLens — Deployment & Operational Readiness (Task 9.8)

DataLens separates offline batch data processing from read-only online serving:

- **Offline pipeline (batch):** Builds `data/marts/datalens.duckdb` once (staging, cleaning, core warehouse, Phase 4/5 SQL marts, and Phase 6 model artifacts).
- **Online API (read-only):** FastAPI opens `DATALENS_DUCKDB_PATH` strictly read-only per request (`readonly_duckdb_connection()`), avoiding DuckDB file-lock conflicts and isolating serving from write permissions.
- **Static frontend:** Vite builds `frontend/dist/` into static HTML/CSS/JS served over any static web server or the included Nginx reverse proxy.

---

## 1. Environment Variables & Configuration Defaults

Backend configuration is loaded by [`backend/core/config.py`](../../backend/core/config.py) using the `DATALENS_` prefix (see [`.env.example`](../../.env.example)):

| Variable | Default | Notes |
| :--- | :--- | :--- |
| `DATALENS_ENV` | `development` | Set to `production` in deployed instances |
| `DATALENS_API_HOST` | `127.0.0.1` | Bind host (`0.0.0.0` inside containers) |
| `DATALENS_API_PORT` | `8000` | Backend HTTP port |
| `DATALENS_API_PREFIX` | `/api/v1` | Base path for analytics routes |
| `DATALENS_DUCKDB_PATH` | `data/marts/datalens.duckdb` | Read-only DuckDB warehouse & marts file |
| `DATALENS_CORS_ORIGINS` | `["http://127.0.0.1:5173","http://localhost:5173"]` | JSON array of allowed origins (`allow_credentials=False`) |
| `DATALENS_DEFAULT_MAX_QUERY_ROWS` | `5000` | Bounded upper row limit (`1..50000`) |

Frontend build/runtime configuration uses `VITE_API_BASE_URL` (see [`frontend/.env.example`](../../frontend/.env.example)):
- Cross-origin local dev: `http://127.0.0.1:8000`
- Same-origin reverse proxy (such as `deploy/nginx.conf`): `/` (normalizes to `""`, issuing same-origin `/api/v1/...` and `/health` requests)

---

## 2. Health & Readiness Endpoints

- **`GET /health` (liveness):** Returns HTTP `200` (`{"status": "ok", ...}`) without opening DuckDB. Use this to verify the ASGI process is alive.
- **`GET /health/ready` (readiness):** Opens `DATALENS_DUCKDB_PATH` in `read_only=True` mode and checks `marts.mart_refresh_runs` for a `succeeded` refresh. Returns HTTP `200` (`{"status": "ready", "duckdb_mode": "read_only", ...}`) when ready, or HTTP `503` (`database_unavailable` / `marts_not_ready`) without leaking host paths or stack traces.

---

## 3. Single-Host Windows 11 Production Preview

1. Ensure `data/marts/datalens.duckdb` exists and passes readiness checks.
2. Build static frontend assets from `frontend/`:
   ```powershell
   cd frontend
   npm ci
   npm run build
   cd ..
   ```
3. Run FastAPI without `--reload` from the repository root:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1
   ```
4. Serve `frontend/dist/` behind a reverse proxy (Nginx/Caddy/IIS) routing `/api/` and `/health` to `http://127.0.0.1:8000` and falling back unmatched GET requests to `/index.html`, or run `npm run preview` inside `frontend/` with matching `DATALENS_CORS_ORIGINS`.

---

## 4. Container & Reverse-Proxy Configuration

Repository manifests provided for reproducible Linux/OCI deployment:
- [`deploy/backend.Dockerfile`](../../deploy/backend.Dockerfile) — Python `3.12-slim` non-root container running `uvicorn` on port `8000` with `/health/ready` `HEALTHCHECK`.
- [`deploy/frontend.Dockerfile`](../../deploy/frontend.Dockerfile) — Multi-stage Node `22-alpine` Vite build served by `nginx:1.27-alpine`.
- [`deploy/nginx.conf`](../../deploy/nginx.conf) — SPA fallback (`try_files`), `/api/` & `/health` reverse proxy, and defensive security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Content-Security-Policy`).
- [`compose.yaml`](../../compose.yaml) — Mounts `./data/marts` read-only (`:ro`) into the backend container and exposes Nginx on `127.0.0.1:8080`.

Before building with `docker compose up --build`, make sure the host `data/marts/datalens.duckdb` file has already been built by the pipeline. If hosting publicly behind TLS, terminate HTTPS in your edge proxy/platform, set `DATALENS_CORS_ORIGINS` to your exact HTTPS origin(s), and restrict or authenticate traffic at the network boundary as needed.

> **Environment Limitation:** Docker Engine is not installed on the local Windows 11 build host used for verification (`docker` CLI absent), and no cloud hosting provider was provisioned. Container image builds and multi-container runtime smoke tests must be executed on a host with Docker or by your target hosting platform.
