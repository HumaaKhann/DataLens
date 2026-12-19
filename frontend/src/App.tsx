/** Root application shell routing between all Phase 8 DataLens analytical views. */

import { useAppRoute } from "./hooks/useAppRoute";
import { useBackendHealth } from "./hooks/useBackendHealth";
import { AppShell } from "./layouts/AppShell";
import { CohortsPage } from "./pages/CohortsPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ProductsPage } from "./pages/ProductsPage";
import { RevenuePage } from "./pages/RevenuePage";

export function App() {
  const { route, search, navigate, syncSearch } = useAppRoute();
  const health = useBackendHealth();

  return (
    <AppShell
      route={route}
      onNavigate={navigate}
      backendStatus={health.status}
      backendVersion={health.version}
      onRecheckHealth={health.recheck}
    >
      {route === "overview" ? <OverviewPage /> : null}
      {route === "revenue" ? <RevenuePage search={search} onSyncSearch={syncSearch} /> : null}
      {route === "cohorts" ? <CohortsPage search={search} onSyncSearch={syncSearch} /> : null}
      {route === "products" ? <ProductsPage search={search} onSyncSearch={syncSearch} /> : null}
    </AppShell>
  );
}

export default App;
