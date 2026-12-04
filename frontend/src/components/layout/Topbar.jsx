import React, { useEffect, useState } from "react";
import { useData } from "../../context/DataContext";
import { useNow } from "../../hooks/useNow";
import { formatDateTime, incidentCode } from "../../utils/format";
import Icon from "../common/Icon";
import { getVisitorAiMode } from "../../services/apiClient";

const ROUTE_META = {
  dashboard: { section: "Overview", title: "Operational Overview" },
  incidents: { section: "Operations", title: "Incident Management" },
  incident: { section: "Operations · Incidents", title: "Incident Investigation" },
  resources: { section: "Operations", title: "Resource Inventory" },
  recommendations: { section: "Operations", title: "Operator Decision Centre" },
  dispatch: { section: "Operations", title: "Dispatch Simulation & Controls" },
  history: { section: "Monitoring", title: "Activity & Audit History" },
  settings: { section: "System", title: "AI Provider Settings" },
  notfound: { section: "Navigation", title: "Page Not Found" },
};

const CONNECTION_LABELS = {
  connected: "Connected",
  unavailable: "Connection unavailable",
  checking: "Checking connection",
};

export default function Topbar({ route, theme = "light", onToggleTheme, onOpenMobileNav, onOpenCreateIncident }) {
  const { health, systemStatus, liveStatus, refreshing, refreshAll } = useData();
  const now = useNow(30000);
  const [visitorAiMode, setVisitorAiMode] = useState(getVisitorAiMode);

  useEffect(() => {
    const syncMode = () => setVisitorAiMode(getVisitorAiMode());
    window.addEventListener("resq-ai-mode-change", syncMode);
    window.addEventListener("storage", syncMode);
    return () => {
      window.removeEventListener("resq-ai-mode-change", syncMode);
      window.removeEventListener("storage", syncMode);
    };
  }, []);
  const meta = ROUTE_META[route.name] || ROUTE_META.dashboard;
  const title =
    route.name === "incident" && route.id
      ? `${meta.title} · ${incidentCode(route.id)}`
      : meta.title;
  const providers = systemStatus?.feed_providers || [];
  const feedState = providers.some((provider) => provider.status === "offline")
    ? "offline"
    : providers.length > 0 && providers.every((provider) => provider.status === "ok")
      ? "ok"
      : "checking";
  const platformLlmAvailable = Boolean(systemStatus?.llm_enabled && systemStatus?.llm_configured);
  const agentMode = visitorAiMode === "rules"
    ? "Rules only (you)"
    : platformLlmAvailable ? "LLM on" : "Rules fallback";

  return (
    <header className="topbar">
      <div className="topbar-left">
        <button
          type="button"
          className="icon-btn mobile-menu-btn"
          onClick={onOpenMobileNav}
          aria-label="Open navigation menu"
        >
          <Icon name="menu" size={20} />
        </button>
        <div>
          <div className="topbar-breadcrumb">{meta.section}</div>
          <h1 className="topbar-title">{title}</h1>
          <div className="system-status-strip" role="status" aria-label="System operating status">
            <span className="system-status-item">Agents: {agentMode}</span>
            <span className="system-status-item">
              Dispatch: {systemStatus?.dispatch_mode || "checking"}
              {systemStatus?.dispatch_paused ? " (paused)" : ""}
            </span>
            <span className={`system-status-item system-status-feed-${feedState}`}>Feeds: {feedState}</span>
          </div>
        </div>
      </div>

      <div className="topbar-right">
        <span className="sim-chip" title="Simulated or manually entered academic data only">
          Simulated / Reported Data
        </span>

        <div
          className={`conn-pill conn-pill-${health.state}`}
          role="status"
          title={health.error || "Verified via GET /health"}
        >
          <span className={`conn-dot conn-${health.state}`} aria-hidden="true" />
          <span>{CONNECTION_LABELS[health.state] || "Checking connection"}</span>
        </div>

        <div className={`live-pill live-pill-${liveStatus}`} role="status" title="Live updates use Server-Sent Events; polling is the fallback">
          <span className="live-dot" aria-hidden="true" />
          <span>{liveStatus === "live" ? "LIVE" : liveStatus === "polling" ? "POLLING" : "RECONNECTING"}</span>
        </div>

        <button
          type="button"
          className="theme-toggle"
          onClick={onToggleTheme}
          aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
          aria-pressed={theme === "dark"}
          title={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
        >
          <span className="theme-toggle-icon" aria-hidden="true">
            <Icon name={theme === "dark" ? "sun" : "moon"} size={14} />
          </span>
          <span className="theme-toggle-label">{theme === "dark" ? "Light mode" : "Dark mode"}</span>
        </button>

        <span className="topbar-clock tabular" aria-label="Current local time">
          {formatDateTime(now)}
        </span>

        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={refreshAll}
          disabled={refreshing}
          title="Refresh data from FastAPI backend"
        >
          <Icon name="refresh" size={15} className={refreshing ? "spin" : ""} />
          <span>{refreshing ? "Syncing..." : "Refresh"}</span>
        </button>

        {onOpenCreateIncident && (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => onOpenCreateIncident()}
          >
            <Icon name="plus" size={15} />
            <span>Report Incident</span>
          </button>
        )}
      </div>
    </header>
  );
}

