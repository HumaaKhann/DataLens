/** Task 8.2 responsive application shell with accessible mobile drawer focus & inert control. */

import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";

import type { BackendStatus } from "../hooks/useBackendHealth";
import { getNavItem, NAV_ITEMS, type AppRoute } from "../types/navigation";
import { getDrawerA11yState } from "../utils/viewState";

interface AppShellProps {
  readonly route: AppRoute;
  readonly onNavigate: (route: AppRoute) => void;
  readonly backendStatus: BackendStatus;
  readonly backendVersion: string | null;
  readonly onRecheckHealth: () => void;
  readonly children: ReactNode;
}

const MOBILE_MEDIA_QUERY = "(max-width: 1023px)";

const STATUS_META: Record<BackendStatus, { label: string; className: string }> = {
  checking: { label: "Checking API...", className: "dl-status-pill dl-status-warn" },
  connected: { label: "API Connected", className: "dl-status-pill dl-status-ok" },
  unreachable: { label: "API Unreachable", className: "dl-status-pill dl-status-err" },
};

export function AppShell({
  route,
  onNavigate,
  backendStatus,
  backendVersion,
  onRecheckHealth,
  children,
}: AppShellProps) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [isMobileViewport, setIsMobileViewport] = useState(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return false;
    }
    return window.matchMedia(MOBILE_MEDIA_QUERY).matches;
  });

  const sidebarId = useId();
  const menuBtnRef = useRef<HTMLButtonElement>(null);
  const firstNavLinkRef = useRef<HTMLAnchorElement>(null);
  const mainRef = useRef<HTMLElement>(null);
  const wasDrawerOpenRef = useRef(false);
  const closeReasonRef = useRef<"dismiss" | "navigate" | null>(null);

  const activeItem = getNavItem(route);
  const healthMeta = STATUS_META[backendStatus];
  const drawerA11y = getDrawerA11yState(isMobileViewport, drawerOpen);

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return;
    }
    const mql = window.matchMedia(MOBILE_MEDIA_QUERY);
    const updateMatch = () => {
      setIsMobileViewport(mql.matches);
      if (!mql.matches) {
        setDrawerOpen(false);
      }
    };
    updateMatch();
    mql.addEventListener("change", updateMatch);
    return () => mql.removeEventListener("change", updateMatch);
  }, []);

  const dismissDrawer = useCallback(() => {
    closeReasonRef.current = "dismiss";
    setDrawerOpen(false);
  }, []);

  useEffect(() => {
    if (!drawerOpen) {
      return;
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        dismissDrawer();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [drawerOpen, dismissDrawer]);

  useEffect(() => {
    const prevOpen = wasDrawerOpenRef.current;
    wasDrawerOpenRef.current = drawerOpen;

    if (!prevOpen && drawerOpen && isMobileViewport) {
      firstNavLinkRef.current?.focus();
    } else if (prevOpen && !drawerOpen) {
      if (closeReasonRef.current === "dismiss") {
        menuBtnRef.current?.focus();
      } else if (closeReasonRef.current === "navigate") {
        mainRef.current?.focus();
      }
      closeReasonRef.current = null;
    }
  }, [drawerOpen, isMobileViewport]);

  const handleNavClick = (event: React.MouseEvent<HTMLAnchorElement>, target: AppRoute) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }
    event.preventDefault();
    onNavigate(target);
    if (drawerOpen) {
      closeReasonRef.current = "navigate";
      setDrawerOpen(false);
    }
  };

  return (
    <div className="dl-shell">
      <a className="skip-link" href="#main-content">
        Skip to main content
      </a>

      <div
        className={`dl-backdrop${drawerOpen ? " dl-backdrop-open" : ""}`}
        onClick={dismissDrawer}
        aria-hidden="true"
      />

      <aside
        id={sidebarId}
        className={`dl-sidebar${drawerOpen ? " dl-sidebar-open" : ""}`}
        aria-label="Primary workbench navigation"
        aria-hidden={drawerA11y.ariaHidden}
        inert={drawerA11y.isDrawerHidden}
      >
        <div className="dl-brand">
          <span className="dl-brand-mark" aria-hidden="true">
            DL
          </span>
          <div>
            <p className="dl-brand-title">DataLens</p>
            <p className="dl-brand-sub">Commercial Intelligence</p>
          </div>
          {isMobileViewport && drawerOpen ? (
            <button
              type="button"
              className="dl-drawer-close-btn"
              onClick={dismissDrawer}
              aria-label="Close navigation menu"
            >
              Close
            </button>
          ) : null}
        </div>

        <p className="dl-nav-group-label" id="nav-core-analytics">
          Core Analytics
        </p>
        <nav aria-labelledby="nav-core-analytics">
          <ul className="dl-nav-list">
            {NAV_ITEMS.filter((item) => item.group === "core").map((item, idx) => {
              const isActive = item.route === route;
              return (
                <li key={item.route}>
                  <a
                    ref={idx === 0 ? firstNavLinkRef : undefined}
                    href={item.path}
                    className="dl-nav-link"
                    aria-current={isActive ? "page" : undefined}
                    onClick={(event) => handleNavClick(event, item.route)}
                  >
                    <span className="dl-nav-label">{item.label}</span>
                    <span className="dl-nav-desc">{item.description}</span>
                  </a>
                </li>
              );
            })}
          </ul>
        </nav>

        <p className="dl-nav-group-label" id="nav-intelligence-analytics">
          Customer, Product &amp; Segments
        </p>
        <nav aria-labelledby="nav-intelligence-analytics">
          <ul className="dl-nav-list">
            {NAV_ITEMS.filter((item) => item.group === "intelligence").map((item) => {
              const isActive = item.route === route;
              return (
                <li key={item.route}>
                  <a
                    href={item.path}
                    className="dl-nav-link"
                    aria-current={isActive ? "page" : undefined}
                    onClick={(event) => handleNavClick(event, item.route)}
                  >
                    <span className="dl-nav-label">{item.label}</span>
                    <span className="dl-nav-desc">{item.description}</span>
                  </a>
                </li>
              );
            })}
          </ul>
        </nav>

        <div className="dl-sidebar-footer">
          <strong>Analytical Lenses</strong>
          <span>
            <b>Lens 1:</b> All valid paid &amp; C-cancellation commercial lines (incl. guest
            orders).
          </span>
          <span>
            <b>Lens 2:</b> Identified buyers only (<code>customer_id</code> non-null).
          </span>
        </div>
      </aside>

      <div className="dl-main-wrap">
        <header className="dl-topbar">
          <div className="dl-topbar-left">
            <button
              ref={menuBtnRef}
              type="button"
              className="dl-menu-btn"
              aria-expanded={drawerA11y.menuButtonExpanded}
              aria-controls={sidebarId}
              onClick={() => {
                if (drawerOpen) {
                  dismissDrawer();
                } else {
                  setDrawerOpen(true);
                }
              }}
            >
              {drawerOpen ? "Close" : "Menu"}
            </button>
            <span className="dl-topbar-crumb">
              DataLens Workbench / <strong>{activeItem.label}</strong>
            </span>
          </div>

          <div className="dl-header-meta">
            <button
              type="button"
              className={healthMeta.className}
              onClick={onRecheckHealth}
              title="Click to recheck FastAPI backend connectivity"
            >
              <span className="dl-status-dot" aria-hidden="true" />
              <span>
                {healthMeta.label}
                {backendStatus === "connected" && backendVersion ? ` (v${backendVersion})` : ""}
              </span>
            </button>
          </div>
        </header>

        <main ref={mainRef} id="main-content" className="dl-content" tabIndex={-1}>
          {children}
        </main>
      </div>
    </div>
  );
}
