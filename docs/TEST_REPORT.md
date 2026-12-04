# Test report

> ACADEMIC PROTOTYPE | DEMO DATA IS SIMULATED | AUTO DISPATCH IS VIRTUAL | NOT FOR REAL EMERGENCIES

**Run date:** 4 December 2026
**Environment:** Fedora Linux, Python 3.14.8, Node 22.23.1, FastAPI 0.165.0, pytest 9.2.0, Vite 6.4.6
**Code under test:** `feature/final-release-sync` integration candidate (version 0.13.0)
**Settings:** automatic feed sync off, LLM off; Gemini transport tested with mocked HTTP responses

## Summary

| Check | Result |
|---|---|
| Backend tests (`pytest`) | **320 passed, 0 failed**, 1 existing Starlette/httpx deprecation warning |
| Frontend production build (`npm run build`) | Passed |
| Upgrade of a database created by the previous code | Passed: records kept, history copied into the action log, foreign-key check clean |
| Previously recorded browser walkthrough (headless Chromium, prior revision) | Passed for the steps below; not repeated for this release candidate |

These are local verification results; hosted pull-request CI is a separate check. Feed background loops are disabled inside the isolated pytest fixture, and the production default is also disabled unless explicitly enabled with RESQ_ALERT_AUTO_SYNC_ENABLED=true. The no-environment-variable configuration defaults are covered by tests. The release verifier was also run locally: dependency install, backend tests, frontend install/build, isolated in-process API acceptance flow (including stale approval HTTP 409 and three virtual AUTO cyclone assignments), system-status check, Postman regeneration and committed-file comparison all passed. It used temporary databases, disabled live feed sync and made no LLM provider calls. Rerun on the machine used for the demonstration:

```bash
cd backend && pytest -q
cd ../frontend && npm ci && npm run build
```

## Results by synopsis test area (section 12)

| Test area | Acceptance condition | Evidence (test files and test counts) | Result |
|---|---|---|---|
| Functional | Incident, inventory, recommendation approval, response-plan reservation and lifecycle actions | test_incidents, test_resources, test_resource_management, test_decisions, test_incident_lifecycle, test_response_plans | Pass |
| Agent logic | Documented severity/vulnerability scoring and priority rules | test_severity, test_prioritization, test_area_priority, test_agent_pipeline, test_assessment_agents | Pass |
| Resource matching | Separate demonstration ratios; never recommend above available stock | test_recommendations, test_response_plans, test_dispatch | Pass |
| Integration | Five-agent flow, demo scenarios, feed outages and optional LLM path | test_synopsis_requirements, test_demo_api, test_alerts_api, test_llm_client, test_llm_smoke_test | Pass (backend) |
| API | Expected status codes and bodies, including stale-approval HTTP 409 and safe system status | FastAPI test client; test_postman_export, test_system_status | Pass (backend) |
| Usability review | Record issues and improve confusing steps | `docs/usability/USABILITY_REVIEW_SCRIPT.md` and `USABILITY_RESULTS_TEMPLATE.md` | **Not yet performed** |

The current release contains **320 collected backend tests**. The exact test set is discoverable with `cd backend && .venv/bin/pytest --collect-only -q`; per-file counts are intentionally omitted here so this report cannot silently retain stale counts after test additions.

## Sample scenarios

| Scenario | How it is tested | Result |
|---|---|---|
| Flood, cyclone, earthquake demos | `test_demo_scenario_creates_labeled_records_and_is_idempotent` (all three) | Pass |
| Adequate stock | `test_recommends_only_needed_quantity_when_plenty_available` | Pass |
| Insufficient stock | `test_never_recommends_more_than_available_and_groups_shared_types` | Pass |
| Unavailable stock | `test_ignores_unavailable_limited_and_zero_quantity_resources` | Pass |
| Severity level boundaries | `test_level_thresholds` | Pass |

## Final-release feature coverage (0.13.0)

- Feed outage tests check one warning per provider failure streak, offline status, retry backoff, and recovery. Saved alerts remain available while a provider is offline.
- Recommendation tests check current stock, simulated reservations, stale approvals returning 409 without changing pending state, rejection without stock, and competing approvals.
- Vulnerability tests cover the six allowed values, empty defaults, duplicate/unknown-value rejection, explicit-over-keyword precedence and the unchanged 5-point maximum. Migration 015 is additive.
- Demo tests confirm scenario inventory sizes, visible shortfalls and preservation of active virtual assignments on repeat runs.
- LLM smoke tests cover disabled/keyless no-write skips, agent modes/rationales, rules fallback and safe error output.
- Final-polish contract tests cover no-environment-variable defaults, SafetyBanner removal and retained safety disclaimers.
- Release tests cover the gated AUTO demo launcher; system-status tests cover LLM/AUTO flags, request-scoped visitor AI mode, key non-disclosure and Gemini runtime access restrictions.
- Gemini tests cover process-memory configuration/clear/failure behavior, local-client restrictions (including missing-client fail-closed behaviour), environment-pool override/restore, credential redaction, secret non-disclosure, the Google-compatible endpoint, Bearer auth and JSON Schema response mode.
- The release verifier checks the stale-stock HTTP 409/pending-state contract, virtual AUTO cyclone flow, `/api/system/status`, and deterministic 56-request Postman export.

## Postman API collection

Import docs/postman_collection.json into Postman. It is generated from the current
FastAPI OpenAPI document by backend/scripts/export_postman.py, includes request
examples from backend/examples/, and defines a baseUrl collection variable
(default http://127.0.0.1:8000). Regenerate it after API schema changes by running
python scripts/export_postman.py from the backend directory.

The generated collection currently contains 56 requests across the OpenAPI operations. The exporter needs the project's existing backend environment, but does not need
the API server to be running or any environment variables to be set.

## Previously recorded browser walkthrough (prior revision)

Scripted with the flood demo data. It was run by an AI coding assistant, **not** by a
human tester, and does not replace the usability review.

- The dashboard, incident list and detail, resources, recommendations, dispatch,
  alert and history pages and the incident form opened, with no page errors captured.
- A recommendation was approved through the confirmation dialog.
- A response plan and a status change (made through the API) appeared in Activity History.
- The AUTO option was disabled on the Dispatch page.

Not covered: submitting the incident form in the browser, adding or editing resources in
the browser, mobile layout, live GDACS/USGS feeds, a real LLM provider, and `run.bat`.
Map background tiles could not load on the test machine's restricted network.

## Defects fixed in this round

| Defect | Fix |
|---|---|
| Activity History omitted status changes and other actions | New action log and history page |
| AUTO approvals were described as operator decisions with nothing reserved | Corrected text and actor |
| Recency points never aged | Open incidents are re-scored when read |
| "No hospitals nearby" earned vulnerability points | Clearly ruled-out mentions are ignored |
| Dispatch settings panel was never shown | Added to the Dispatch page |
| A report too short after whitespace cleanup caused an unhandled error (found while testing the new code) | Returns a 422 field message |

## Release-candidate manual checks still outstanding

The local release verifier is automated and does not replace these human checks:

- Run `./run.sh --demo` on Linux and `run.bat --demo` on Windows; watch the synthetic cyclone records populate the browser dashboard and confirm the dispatch audit entries. The Windows batch file was not executed in this Linux environment.
- Open `/api/system/status` in the browser and confirm the LLM, dispatch, version and GDACS/USGS values match the intended local environment.
- With internet access on, inspect the feed indicators; then disable network access and verify offline status on the Alerts and Dashboard views, saved-alert continuity and recovery after reconnecting. This visual browser test was not performed in this round.
- Enter a real Gemini API key on the AI Settings page and confirm the live connection test succeeds; then run an agent pipeline and capture traces showing `mode: llm`. No provider key was available or used in this release verification.
- Complete the three-classmate protocol in `USABILITY_REVIEW.md` and record only real observations. It remains **not yet performed**.

## Manual verification checklist for the PR reviewer

The automated suite covers the backend contracts. The following browser/client checks
should also be completed against a running local build before presenting the project:

1. Stale stock: create two recommendations that each require the same limited pool,
   approve the first, then approve the second. Expect HTTP 409 naming the resource and
   remaining quantity; the second recommendation must remain pending.
2. Vulnerable groups: create the same incident once without a selection and once
   with a confirmed vulnerable group. Compare the vulnerable-population factor; it must
   award at most 5 points and the explicit selection must override conflicting keywords.
3. Postman: import docs/postman_collection.json, set the collection baseUrl variable,
   and open the included incident/resource/decision example requests.
4. Offline feeds: start with no internet access. Expect one short warning per provider
   outage streak, an offline status from GET /api/alerts/sources and the indicator on
   both Alerts and Dashboard. Repeated retries should not add warning spam; reconnecting
   should clear the provider status.

These manual UI/client checks were not represented as completed by the pytest/build runs. The release-candidate browser, online/offline feed indicator, `run.bat`, real-key Gemini test and LLM smoke test and three-classmate usability review remain outstanding.

## Known limitations

- No login or roles.
- Negation handling covers only a few clear phrasings. Other wording that rules a group
  out still scores points.
- Approving a recommendation rechecks and earmarks available capacity without
  changing physical quantities. A simulated response plan turns the earmark into an
  active virtual reservation. Stale approvals return 409 and remain pending.
- A recommendation remains a snapshot. Approval rechecks current stock; if a gap is
  found, regenerate it after checking inventory. Older pending recommendations for
  the same incident stay in the list.
- Severity weights and allocation ratios are not validated; no accuracy is claimed.
- Provider outage status is held in process memory; saved alert data remains in SQLite.
- During a provider outage, fresh feed data is delayed by the capped retry backoff.


### Atomic Reservation Ledger (`migration 016`) & Evidence Update

- Added `backend/app/reservations.py`, migration `016_create_recommendation_reservations`, `backend/tests/test_recommendation_reservations.py`, and `backend/tests/test_offline_defaults.py`.
- Added workflow Postman collection in `docs/postman/ResQ_Command_API.postman_collection.json`, rendered OpenStreetMap screenshots `11` & `12`, and usability facilitator script + blank results template in `docs/usability/`.


## Public deployment verification boundary

The public Vercel demo runs in public-demo mode. The backend blocks public Gemini-key configuration and external-feed sync, makes dispatch settings read-only, applies a per-instance in-memory request limit, and seeds synthetic scenarios when a fresh function instance has an empty local database. Vercel function-local SQLite is not durable across cold starts or instances. The demo has no authenticated user accounts or role-based access control; the in-memory request limit is only a best-effort guardrail and is not a global quota. Platform Gemini credentials are server-side, but visitor-triggered advisory calls can consume configured provider quota. Do not enter personal, confidential, or real incident information.
