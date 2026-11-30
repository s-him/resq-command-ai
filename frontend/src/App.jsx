import React, { lazy, Suspense, useState } from "react";
import EmptyState from "./components/common/EmptyState";
import IncidentFormModal from "./components/incidents/IncidentFormModal";
import AppShell from "./components/layout/AppShell";
import { DataProvider } from "./context/DataContext";
import { ToastProvider } from "./context/ToastContext";
import { navigate, useHashRoute } from "./hooks/useHashRoute";

const ActivityHistory = lazy(() => import("./pages/ActivityHistory"));
const Alerts = lazy(() => import("./pages/Alerts"));
const Dashboard = lazy(() => import("./pages/Dashboard"));
const IncidentDetails = lazy(() => import("./pages/IncidentDetails"));
const Incidents = lazy(() => import("./pages/Incidents"));
const Recommendations = lazy(() => import("./pages/Recommendations"));
const Resources = lazy(() => import("./pages/Resources"));
const ResponsePlans = lazy(() => import("./pages/ResponsePlans"));
const AISettings = lazy(() => import("./pages/AISettings"));

function RoutedWorkspace({ route, onOpenCreateIncident }) {
  switch (route.name) {
    case "dashboard":
      return <Dashboard onOpenCreateIncident={onOpenCreateIncident} />;
    case "incidents":
      return <Incidents onOpenCreateIncident={onOpenCreateIncident} />;
    case "incident":
      return <IncidentDetails incidentId={route.id} />;
    case "resources":
      return <Resources />;
    case "recommendations":
      return <Recommendations />;
    case "dispatch":
      return <ResponsePlans />;
    case "alerts":
      return <Alerts />;
    case "history":
      return <ActivityHistory />;
    case "settings":
      return <AISettings />;
    default:
      return (
        <div className="surface-card">
          <EmptyState
            icon="compass"
            title="Page not found"
            description="The requested view does not exist in this prototype."
            actionLabel="Return to Operational Overview"
            onAction={() => navigate("#/")}
          />
        </div>
      );
  }
}

export default function App() {
  const route = useHashRoute();
  const [createModalState, setCreateModalState] = useState({
    open: false,
    preset: null,
  });

  function handleOpenCreateIncident(preset = null) {
    setCreateModalState({ open: true, preset: typeof preset === "string" ? preset : null });
  }

  return (
    <ToastProvider>
      <DataProvider>
        <AppShell route={route} onOpenCreateIncident={handleOpenCreateIncident}>
          <Suspense
            fallback={
              <div className="surface-card" role="status">
                Loading workspace…
              </div>
            }
          >
            <RoutedWorkspace
              route={route}
              onOpenCreateIncident={handleOpenCreateIncident}
            />
          </Suspense>
        </AppShell>

        <IncidentFormModal
          open={createModalState.open}
          initialPreset={createModalState.preset}
          onClose={() => setCreateModalState({ open: false, preset: null })}
        />
      </DataProvider>
    </ToastProvider>
  );
}
