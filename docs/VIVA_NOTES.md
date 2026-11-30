# Viva Notes — ResQ Command

> **ACADEMIC PROTOTYPE | DEMO DATA IS SIMULATED | AUTO DISPATCH IS VIRTUAL | NOT FOR REAL EMERGENCIES**

This guide maps the approved project statement to the implementation. “AI-powered” refers to the specialist-agent workflow with optional LLM-assisted explanations; severity scoring, prioritisation and resource/stock decisions remain deterministic rules. The project does not forecast disasters or contact real emergency services.

## 1. Project-statement traceability

| Exact statement sentence | Implementation files | API endpoints | Test evidence | Existing screenshots |
|---|---|---|---|---|
| **“An AI-powered disaster management system for emergencies like cyclones, floods and earthquakes.”** | `backend/app/alert_sources.py`, `backend/app/alert_service.py`, `backend/app/routers/alerts.py`, `backend/app/demo_service.py`, `backend/app/routers/demo.py` | `POST /api/alerts/sync`, `GET /api/alerts`, `GET /api/alerts/sources`, `POST /api/demo/simulate` | `test_alerts_api.py`, `test_alert_sources.py`, `test_alert_promotion.py`, `test_demo_api.py` | `docs/screenshots/01-dashboard.png`, `docs/screenshots/09-alert-intelligence.png` |
| **“It uses multiple AI agents to detect emergencies, analyze their severity and coordinate response activities.”** | `backend/app/incident_workflow.py`, `backend/app/agent_orchestrator.py`, `backend/app/agents/monitoring_agent.py`, `severity_agent.py`, `prioritization_agent.py`, `resource_allocation_agent.py`, `notification_agent.py`, `backend/app/llm/client.py`, `backend/app/routers/system.py`, `frontend/src/pages/AISettings.jsx` | `POST /api/incidents`, `POST /api/incidents/{incident_id}/agent-runs`, `GET /api/incidents/{incident_id}/agent-trace`, `POST /api/system/llm/gemini`, `DELETE /api/system/llm/gemini` | `test_agent_pipeline.py`, `test_agent_trace_api.py`, `test_assessment_agents.py`, `test_llm_client.py`, `test_llm_smoke_test.py`, `test_system_status.py` | `docs/screenshots/04-incident-detail.png`, `docs/screenshots/10-activity-history.png` |
| **“It prioritizes affected areas by urgency and number of people at risk.”** | `backend/app/severity.py`, `backend/app/prioritization.py`, `backend/app/routers/incidents.py`, `frontend/src/components/dashboard/AreaPriorityTable.jsx`, `PriorityQueueTable.jsx` | `GET /api/incidents/priority`, `GET /api/incidents/areas/priority` | `test_severity.py`, `test_prioritization.py`, `test_area_priority.py` | `docs/screenshots/01-dashboard.png`, `docs/screenshots/03-incidents.png` |
| **“It dispatches rescue teams, ambulances, shelters and essential resources automatically.”** | `backend/app/recommendations.py`, `recommendation_repository.py`, `auto_dispatch_service.py`, `auto_dispatch_repository.py`, `dispatch_settings_repository.py`, `response_plan_repository.py`, `backend/app/routers/dispatch.py`, `routers/response_plans.py`, `frontend/src/components/dispatch/DispatchSettingsPanel.jsx` | `POST /api/incidents/{incident_id}/recommendation`, `POST /api/recommendations/{recommendation_id}/decision`, `/api/dispatch/settings` (GET/PATCH), `GET /api/dispatch/deployments`, `GET /api/dispatch/audit`, `POST /api/demo/simulate` | `test_decisions.py`, `test_response_plans.py`, `test_dispatch.py`, `test_demo_api.py`, `test_system_status.py` | `docs/screenshots/06-recommendations.png`, `07-approval-confirm.png`, `08-dispatch.png` |
| **“A real-time dashboard displays alerts, disaster locations, available resources and rescue operations.”** | `backend/app/event_hub.py`, `backend/app/routers/events.py`, `routers/alerts.py`, `routers/resources.py`, `frontend/src/context/DataContext.jsx`, `frontend/src/components/dashboard/DashboardLivePanels.jsx`, `frontend/src/components/incidents/IncidentMapPanel.jsx`, `frontend/src/pages/Alerts.jsx` | `GET /api/events/stream`, `GET /api/alerts`, `GET /api/alerts/sources`, `GET /api/resources`, `GET /api/system/status` | `test_event_hub.py`, `test_alerts_api.py`, `test_resource_management.py`, `test_system_status.py` | `docs/screenshots/01-dashboard.png`, `05-resources.png`, `09-alert-intelligence.png` |

The screenshot files are illustrative captures already in the repository. They are not evidence that the final release UI was manually re-tested in a browser during this release task.

## 2. Architecture summary

### End-to-end flow

```text
GDACS / USGS public feeds                 Operator-entered incident
          |                                         |
          v                                         v
  Provider adapters + normalisation          Incident validation
          |                                         |
          v                                         |
  SQLite external-alert register                      |
          |                                         |
          +----> Human review before promotion <-----+
                            |
                            v
                  Incident workflow
                            |
               +------------+-------------+
               |                          |
               v                          v
       Deterministic severity       Five specialist agents
       and factor breakdown         (LLM optional; rules fallback)
               |                          |
               +------------+-------------+
                            v
                 Incident + area priority
                            |
                            v
                 Resource recommendation
                            |
              +-------------+--------------+
              |                            |
              v                            v
          MANUAL                         AUTO
     Operator decision             Explicit environment gate
     + response plan                + severity threshold
              |                     + emergency pause switch
              |                     + audit ledger
              +-------------+--------------+
                            v
               SQLite virtual reservation /
                  assignment records
                            |
                            v
                   EventHub / SSE
                            |
                            v
              React dashboard refreshes
              source-of-truth REST data
```

### Agents and pipeline

The incident orchestrator runs five named agents in sequence: Monitoring, Severity, Prioritization, Resource Allocation and Notification. The saved trace records each agent's execution mode (`llm` or `rules`), rationale, confidence field and duration. A local AI Settings page can configure Gemini after a successful test; the key is kept in backend process memory only and is forgotten on restart. The confidence field is an agent-provided heuristic value; it is **not** a statistically calibrated probability. LLM calls are disabled by default, require environment configuration, and fall back to rules when unavailable or invalid. LLM text cannot override numeric severity, priority order, resource IDs, stock checks or operator decisions.

### Severity, priority and stock

Severity is an explainable 0–100 prototype score composed of six configured factors: people affected (35), immediate help needs (20), hazard type (10), hazard signal (15), recency (15), and vulnerable population (5). These weights are academic assumptions, not clinically or operationally validated. Incident ordering is deterministic: severity score, people affected, earlier report time, then lower incident ID. Area priority groups open incidents by location and compares urgency and affected-person totals.

Recommendations match reported help needs to registered resource types. Demonstration quantities use illustrative ratios documented in the README: one rescue-team unit per 200 people, one ambulance per 100, one shelter/supply unit per person, and one other-resource unit per 25. These are not official response standards.

Approving a recommendation does not deduct physical stock. It rechecks current capacity inside a serialized `BEGIN IMMEDIATE` transaction, accounting for active simulated plan reservations, deployed AUTO assignments and other approved recommendation holds. A stale/over-subscribed approval returns HTTP 409 and remains pending. A later response-plan simulation records a virtual reservation; completion/rejection/recall follows the application's simulated lifecycle.

### Dispatch modes and real-time updates

- **MANUAL** is the normal default: an operator reviews recommendations and response plans.
- **AUTO** is the automatic dispatch simulation, supervised by a severity threshold, pause switch and audit log. It is disabled unless `RESQ_ALLOW_AUTO_DISPATCH=true` is explicitly set. The default threshold is High. Pausing prevents new AUTO assignments and shortfall retries. Existing virtual assignments remain recorded until their own lifecycle action is taken.
- Both modes change only SQLite simulation records. Neither mode sends people, vehicles, messages or supplies; neither verifies real-world stock.
- The EventHub publishes invalidation events to `GET /api/events/stream`. The React `DataContext` then reloads current records through REST APIs. A polling fallback is used if SSE cannot stay connected. SSE carries refresh signals, not the full authoritative dataset.

## 3. Limitations to state plainly

1. There is no authentication or role-based access control. Operator controls are not protected by user identity.
2. AUTO is simulated dispatch only: assignments and reservations are database records, not real responders, ambulances or supplies.
3. Severity weights and area/resource rules are prototype assumptions and have not been validated against labelled disaster outcomes or official response standards.
4. The LLM is optional, disabled by default and advisory. The AI Settings page can test/configure Gemini in backend memory for the current process; environment configuration also remains available. Deterministic rules remain authoritative; an LLM response is not proof that an incident is real.
5. Distances are Haversine straight-line estimates, not road distances, travel times or ETAs.
6. Demo allocation ratios and scenario inventory are synthetic academic assumptions. Registered quantities are not connected to verified live inventory.
7. GDACS and USGS provide external reports; the system does not predict disasters or infer a reliable affected-population count from a feed magnitude.
8. Feed outage state is process-local, while already saved alert records remain in SQLite. During an outage, newly published provider reports are delayed.
9. Demo alerts, locations, people counts and inventory are synthetic and visibly labelled SIMULATED. They are not current hazard reports.
10. The project is not suitable for real emergency response or life-safety decisions.

## 4. Twelve likely viva questions

**1. What problem does ResQ Command address?**  
It provides one prototype workflow for reviewing disaster reports, recording incidents, scoring and prioritising them, matching registered resources, and displaying simulated response activity.

**2. How does the system receive disaster information, and what happens if feeds fail?**  
It synchronises read-only GDACS and USGS reports and accepts operator-entered incidents. Provider health is exposed by `/api/alerts/sources` and `/api/system/status`. On a provider outage, retries use backoff and previously saved alerts remain available; the dashboard can show the offline state.

**3. Does the system predict cyclones, floods or earthquakes?**  
No. It consumes provider reports and manually entered reports. It validates, scores and prioritises those reports; it does not forecast when or where a disaster will happen.

**4. What are the five agents responsible for?**  
Monitoring summarises the report, Severity explains the rule-based score, Prioritization explains ordering, Resource Allocation explains resource matches, and Notification summarises findings and the next operator step. Their outputs are advisory traces.

**5. How is severity calculated?**  
A deterministic 0–100 weighted score uses people affected (35), immediate help (20), hazard type (10), hazard signal (15), recency (15) and vulnerable population (5). The values are documented prototype weights, not validated probabilities.

**6. How are incidents and affected areas prioritised?**  
Incidents are ordered by severity first, then affected people, then the earlier report time, then the lower ID. Area priority groups open incidents by location and uses their urgency and affected-person totals.

**7. How does resource allocation estimate the number of units?**  
It maps reported help needs to registered resource types and applies the demonstration ratios documented in the README. It never treats those ratios as official staffing standards; unavailable or insufficient stock is shown as a shortfall.

**8. Why does approval check stock again if the recommendation already exists?**  
Inventory may change between recommendation generation and approval. The API rechecks inside `BEGIN IMMEDIATE` so competing decisions cannot over-allocate the same stock. If stock is insufficient, approval returns HTTP 409 and the recommendation stays pending.

**9. What is the difference between MANUAL and AUTO?**  
MANUAL waits for operator recommendation/response-plan decisions and is the normal default. AUTO runs the automatic dispatch simulation for incidents meeting the configured severity threshold, but only when the explicit environment gate is enabled.

**10. How is AUTO stopped and audited?**  
The emergency pause switch blocks new automatic assignments and shortfall retries; switching back to MANUAL or closing the AUTO gate also prevents new AUTO work. The dispatch audit endpoint records simulated actions. Existing assignments remain virtual records and need their own recall/completion action.

**11. Why is the LLM optional, and what can it change?**  
The application remains usable without provider credentials. LLM calls are off by default. Gemini can be configured through AI Settings (held in backend process memory until restart) or through environment settings, and calls fall back to deterministic rules on errors. LLM output can add advisory explanations but cannot change severity scores, priority order, resource IDs, stock checks or dispatch decisions.

**12. Which parts are real and which are simulated?**  
GDACS/USGS reports are external feed data when synchronisation succeeds; operator-entered reports are user input. Demo records and resource pools are synthetic. Dispatch assignments and reservations are virtual SQLite records. No emergency service, real responder, vehicle, messaging system or physical inventory is connected.

---

**Quick references:** [README](../README.md) · [Requirement traceability](TRACEABILITY.md) · [Test report](TEST_REPORT.md) · [Usability review sheet](USABILITY_REVIEW.md)
