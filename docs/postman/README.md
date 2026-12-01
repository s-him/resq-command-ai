# Postman Collection — ResQ Command API

`ResQ_Command_API.postman_collection.json` is a Postman v2.1 collection built directly from the FastAPI backend's live `/openapi.json` specification. Every route, HTTP method, path parameter, and JSON payload field matches the backend's Pydantic schemas.

> **Prototype safety note:** Running this collection only writes local SQLite demonstration records. Approving a recommendation reserves units in the virtual `recommendation_reservations` ledger without changing physical `quantity_available`, without verifying operator identity, and without dispatching real emergency resources.

## What the collection covers (in folder order)

1. **Health Check** — `GET /health`
2. **Resources** — `POST /api/resources` (3 ambulances + 80 shelter beds, labeled `SAMPLE`) and `GET /api/resources`
3. **Incidents & Priority Queue** — `POST /api/incidents` (with coordinates and without coordinates), `GET /api/incidents`, `GET /api/incidents/{{incidentId}}`, `GET /api/incidents/priority`, `GET /api/incidents/areas/priority`
4. **Recommendations (Generate & Retrieve)** — `POST /api/incidents/{{incidentId}}/recommendation` (two competing recommendations generated while 3 ambulances are unreserved, plus one for rejection) and `GET /api/recommendations/{{recommendationId}}`
5. **Decisions, Atomic Reservation & Stale-Stock Conflict**
   - `POST /api/recommendations/{{recommendationId}}/decision` — approves Recommendation A (`200 OK`, `stock_reserved: true`, `dispatch_executed: false`, `operator_identity_verified: false`, reserves 2 of 3 ambulances).
   - `POST /api/recommendations/{{staleRecommendationId}}/decision` — attempts to approve Recommendation B (`409 Conflict` with `detail.code = "insufficient_stock"`, listing `resource_id`, `resource_name`, `requested_quantity: 2`, and `available_quantity: 1`).
   - `GET /api/recommendations/{{staleRecommendationId}}` — confirms rollback left Recommendation B `pending` with `reservations: []`.
   - `POST /api/actions/{{rejectRecommendationId}}/decision` — rejects Recommendation C via the synopsis alias endpoint (`stock_reserved: false`).
6. **Incident History & Resource Verification** — `GET /api/incidents/{{incidentId}}/history` and `GET /api/resources` (verifies `quantity_available` remains `3`, `simulation_reserved_quantity` is `2`, and `simulation_remaining_quantity` is `1`).

## Collection variables

| Variable | Default | How it is populated |
|---|---|---|
| `baseUrl` | `http://127.0.0.1:8000` | Editable in Postman Collection Variables |
| `resourceId`, `shelterResourceId` | `1`, `2` | Saved automatically by the `POST /api/resources` test scripts |
| `incidentId`, `secondIncidentId`, `rejectIncidentId` | `1`, `2`, `3` | Saved automatically by the `POST /api/incidents` test scripts |
| `recommendationId`, `staleRecommendationId`, `rejectRecommendationId` | `1`, `2`, `3` | Saved automatically by the `POST /api/incidents/.../recommendation` test scripts |

## How to import and run

1. **Start the backend on a disposable demo database** (PowerShell from repository root) so your existing `backend/data/relief.db` is untouched:
   ```powershell
   cd backend
   $env:RESQ_ALERT_AUTO_SYNC_ENABLED = "false"
   $env:LLM_ENABLED = "false"
   $env:RELIEF_DATABASE_PATH = "$env:TEMP\resq_postman_demo.db"
   Remove-Item $env:RELIEF_DATABASE_PATH -ErrorAction SilentlyContinue
   python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
2. **Import into Postman:**
   - Open Postman → click **Import** → select `docs/postman/ResQ_Command_API.postman_collection.json`.
3. **Run the full workflow:**
   - Right-click **Autonomous Multi-Agent Disaster Relief & Emergency Dispatch Engine** → **Run collection** → **Run** (keep the request order enabled).
   - Every request includes Postman **Tests** assertions checking status codes, saved IDs, virtual reservation totals, and the `409` stale-stock rollback response.
   - To re-run from scratch, stop `uvicorn`, delete `$env:TEMP\resq_postman_demo.db`, and start `uvicorn` again (otherwise the ambulance pool already has extra stock or prior reservations).
