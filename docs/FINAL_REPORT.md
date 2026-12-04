# Autonomous Multi-Agent Disaster Relief & Emergency Dispatch Engine

**Final project report (draft · release 0.13.0)** · GLA University · B.Tech CS (AI/ML) · 2026-2027

> ACADEMIC PROTOTYPE | DEMO DATA IS SIMULATED | AUTO DISPATCH IS VIRTUAL | NOT FOR REAL EMERGENCIES

**Team:** Kinjal Mishra, Himanshu Saini, Jatin Kumar, Jayant Choudhary
**Guides:** Mr. Preshit Desai and Ms. Anushka Shukla

> Technical source report for the college-format document. The three-classmate usability sessions and human sign-offs are pending; do not present them as completed.

## 1. Abstract

This academic prototype supports reports for hazards such as cyclones, floods and earthquakes. It integrates GDACS/USGS public alerts with manually entered reports, runs five incident agents, calculates rule-based severity, prioritises affected areas, and recommends rescue teams, ambulances, shelters and supplies. Recommendation approval revalidates current stock. The supervised automatic dispatch simulation creates virtual assignments only. A real-time React dashboard presents alerts, incident/resource locations, availability and simulated response operations through SSE. It is not connected to real emergency services.

## 2. Problem and objectives

Coordinators facing several incidents need to compare severity, identify urgent areas and
see suitable resources. The objectives are to record incidents, validate them, score and
rank them transparently, match resources, record operator decisions, and show the results
in one dashboard.

"## 2A. Project statement-to-implementation mapping

| Project-statement claim | Implementation in ResQ Command | Boundary |
|---|---|---|
| Agents detect and assess incidents | GDACS/USGS adapters ingest read-only provider alerts; five specialist incident agents produce explainable traces for an incident | Feed ingestion and agent assessment do not predict disasters or independently verify field truth |
| AI supports severity analysis | SeverityAgent may add an optional LLM rationale; the numeric severity score and six-factor breakdown are deterministic rules | LLM text cannot change the score or severity band |
| Incidents and affected areas are prioritised | Deterministic priority ordering uses severity score, people affected, report time and ID; area grouping is based on recorded location text | No geocoding-based administrative boundary or population model |
| Resources are coordinated | Rule-based matching suggests resources and reports shortages; approvals re-check stock transactionally | Inventory is a prototype register; reservations are virtual |
| Dispatch can be automatic | Gated AUTO mode creates virtual assignments above a configured severity threshold, subject to the pause switch and audit log | No real responder, vehicle, emergency service, or physical stock is touched; MANUAL remains the default |

## 3. Architecture

React 19 and Vite → REST API (FastAPI) → five Python agents → SQLite. The dashboard
receives refresh signals through Server-Sent Events.

| Agent | Responsibility |
|---|---|
| Monitoring | Normalises reports and prepares a draft assessment for human checking |
| Severity | Applies the six-factor rule set |
| Prioritization | Orders open incidents and explains each position |
| Resource Allocation | Matches needs to available stock |
| Notification | Prepares alerts and the operator summary |

An optional LLM can add advisory agent suggestions. The AI Settings page can configure Gemini for the current backend process after a successful connection test; alternatively, environment configuration can be used. LLM output cannot change scores, ranking or allocations.
The automatic dispatch simulation is supervised by a severity threshold, pause
switch and audit log; normal startup remains MANUAL.

## 4. Workflow

1. An operator reviews an external GDACS/USGS alert or submits a manual report, optionally specifying vulnerable groups at risk.
2. It is validated, normalised, saved and scored.
3. The agents run and a pending recommendation is created.
4. Approval rechecks current resource availability in a transaction; a stale or over-allocated request returns HTTP 409 and remains pending. Rejection does not require available stock.
5. For an approved one, the operator creates a response plan and approves it, which
   reserves stock in the simulation ledger.
6. Alerts update and the actions are recorded.

The automatic dispatch simulation is a first-class, explicitly gated demo path supervised by a severity threshold, emergency pause switch and audit log. It creates only virtual database assignments and reservations; no real responder, ambulance or shelter is dispatched. Normal startup remains MANUAL.

## 5. Method

**Severity (0–100):** people affected (35), immediate help (20), hazard type (10),
hazard signal (15), recency (15), vulnerable population (5). Levels: Low below 25,
Medium from 25, High from 50, Critical from 75. The vulnerable-population factor remains capped at 5: explicitly reported children, elderly, hospital, school, pregnant_women or disabled groups take precedence, while description/location keywords remain the fallback when no explicit group is selected.

**Priority:** score, then people affected, then earlier report time, then lower ID.

**Allocation:** each help need maps to a resource type. Demonstration assumptions
are one rescue-team unit per 200 people, one ambulance unit per 100 people, one shelter
or supply unit per person, and one other-resource unit per 25 people. Nearer resources
come first when coordinates exist. Recommendations do not exceed currently available
stock, and shortages are reported. These are illustrative academic assumptions, not
validated staffing or emergency-response guidance.

## 6. Technology

React 19, Vite 6, Leaflet with OpenStreetMap tiles, Python, FastAPI, SQLite, pytest,
Git and GitHub.

## 7. Testing

On 4 December 2026, 320 backend tests passed (one existing Starlette/httpx deprecation warning) and the frontend production build passed. The isolated end-to-end acceptance script passed, including stale-stock HTTP 409 and three virtual AUTO assignments; the frontend production build passed. The real-provider Gemini noke test, human-led three-classmate usability sessions, and fresh manual browser checks remain outstanding; see TEST_REPORT.md.
See `TEST_REPORT.md` for coverage and gaps. The classmate usability review is pending.

## 8. Screenshots

All screenshots use **simulated** data. Map backgrounds did not load where they were
captured; retake the map views with an internet connection.

![Dashboard](screenshots/01-dashboard.png)
![Incident form](screenshots/02-incident-form.png)
![Incident list](screenshots/03-incidents.png)
![Incident detail](screenshots/04-incident-detail.png)
![Resources](screenshots/05-resources.png)
![Recommendations](screenshots/06-recommendations.png)
![Approval](screenshots/07-approval-confirm.png)
![Dispatch simulation](screenshots/08-dispatch.png)
![Alert intelligence](screenshots/09-alert-intelligence.png)
![Activity history](screenshots/10-activity-history.png)

## 9. Limitations

No login or roles; public-demo requests are guarded by a per-instance in-memory limit rather than authenticated quotas; unvalidated severity weights and demonstration allocation ratios; straight-line distances only; vulnerable groups are operator-reported with keyword fallback only when no groups are selected; live resource inventory integration is absent; not suitable for real emergency use.

## 9A. Public demo deployment

The public demonstration is hosted at https://resq-command-ai.vercel.app. It has no authenticated user accounts or role-based access control. Public-demo mode blocks Gemini-key-configuration and external-feed sync, makes dispatch settings read-only, and applies a modest per-instance in-memory request limit. That limit is not a durable global quota or a substitute for authentication. Server-owned Gemini credentials are not returned to the browser, but visitor-triggered advisory calls can consume the configured provider quota; provider-side quotas and usage monitoring remain necessary.

Vercel Functions do not provide durable local SQLite storage. Each fresh function instance seeds the synthetic cyclone, flood and earthquake scenarios when its local database is empty. User edits and generated records are temporary and may disappear on cold starts or when a different instance handles a request. The public demo is for evaluation only; do not enter personal, confidential or real emergency information.

## 10. Future work

Role-based login, verified resource inventory integrations, road-distance estimates, map clustering, multilingual support, shared health state for multi-worker feed sync, and model evaluation if a suitable labelled dataset becomes available.

## 11. References

1. World Meteorological Organization, "Early Warnings for All."
2. UNDRR, "Leveraging AI to enhance multi-hazard early warning systems," 2026.
3. React, "Quick Start." https://react.dev/learn
4. FastAPI, "First Steps." https://fastapi.tiangolo.com/tutorial/first-steps/
5. Leaflet, "Quick Start Guide." https://leafletjs.com/examples/quick-start/
6. Python Software Foundation, "The Python Tutorial." https://docs.python.org/3/tutorial/


### Additional Map Screenshots (Rendered OpenStreetMap Tiles, Sample Data)

![Map — sample incident without coordinates](screenshots/11-map-no-coordinates-sample.png)
![Map — geocoded SIMULATED flood incidents and resources](screenshots/12-map-with-coordinates-sample.png)

### Optional Gemini Advisory Explanation Evidence (Simulated Incident)

![Incident details with deterministic severity breakdown and optional LLM advisory badges](evidence/incident-llm-badge.png)
