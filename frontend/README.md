# DataLens Frontend Workbench

- **Status:** Phase 1 Starter Shell (React + Vite + Strict TypeScript).
- **Role:** Interactive commercial and customer intelligence UI consuming the typed FastAPI + Pydantic backend API (see [ADR-001-architecture.md](../docs/decisions/ADR-001-architecture.md)).

## Local Commands (Windows PowerShell)

```powershell
cd frontend
npm ci
npm run dev
```

Additional verification scripts:

- `npm run typecheck` — Run strict TypeScript project-reference checking (`tsc -b --noEmit`).
- `npm run lint` — Run ESLint across `src/` and configuration files.
- `npm run format:check` — Verify Prettier formatting.
- `npm run build` — Run strict TypeScript project build (`tsc -b`) and Vite production bundle.
