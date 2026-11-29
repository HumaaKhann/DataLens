/** Root application shell routing between Phase 8 Batch 1 core analytics views. */

import { useAppRoute } from "./hooks/useAppRoute";
import { useBackendHealth } from "./hooks/useBackendHealth";
import { AppShell } from "./layouts/AppShell";
import { CohortsPage } from "./pages/CohortsPage";
import { OverviewPage } from "./pages/OverviewPage";
import { RevenuePage } from "./pages/RevenuePage";

export function App() {
  const { route, navigate } = useAppRoute();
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
      {route === "revenue" ? <RevenuePage /> : null}
      {route === "cohorts" ? <CohortsPage /> : null}
    </AppShell>
  );
}

export default App;
