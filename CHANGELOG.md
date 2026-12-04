# Changelog

All notable project changes are recorded here.

## [0.13.0] — 2026-12-04

### Added
- Request-scoped per-visitor AI mode: AI-assisted Auto or Rules only, without changing another visitor's request context.
- Public Vercel demo mode with cold-start synthetic seeding, guarded write paths, disabled public Gemini-key-configuration and external-feed sync, read-only dispatch settings, and a per-instance request guardrail.
- A three-classmate usability protocol and blank results template covering incident creation, severity/priority explanation, resource recommendations, operator decisions, and activity history.
- Explicit optional-AI labelling in incident agent traces and a key-free screenshot documenting the distinction.

### Security and reliability
- Restrict process-memory Gemini key configuration to local development clients; requests without a verifiable local client are rejected.
- Redact configured Gemini pool credentials and supported token formats from provider error messages.
- Ensure a local runtime Gemini key overrides the environment account pool cleanly and clearing it restores the environment pool.
- Isolate `RESQ_GEMINI_ACCOUNTS` in tests and release verification; make account-pool rotation tests deterministic.

### Verification
- Backend: **320 passed, 0 failed** (one Starlette/httpx deprecation warning).
- Frontend production build: passed.
- End-to-end release acceptance script: passed, including stale-stock HTTP 409 and three virtual AUTO assignments.
- GitHub Actions checks for Ryan's integration PR: passed.
- Postman collection: 56 requests; generated from the current OpenAPI schema.

### Deployment and scope
- The public Vercel demo is unauthenticated and uses ephemeral per-function SQLite state; synthetic records are seeded on fresh instances. Public-demo guardrails are best-effort per-instance controls, not authentication or durable rate limiting.
- Platform Gemini credentials are server-side. LLM output remains advisory; deterministic severity, priority, stock validation and virtual dispatch controls remain authoritative.
- This remains an academic prototype, not a real emergency service.

## [0.12.0] — 2026-11-30

### Added
- AI Settings page for entering a Gemini API key, choosing the model, verifying the connection, and clearing the in-memory configuration.
- Gemini uses Google's OpenAI-compatible chat-completions endpoint with Bearer authentication and JSON Schema output; the existing five-agent client and Pydantic validation remain in place.
- API keys entered in the UI are held only in backend process memory, never returned by status APIs, stored in browser storage, written to files, or inserted into SQLite.
- Gemini connection failures now surface sanitized Google HTTP diagnostics without exposing the submitted API key.
- Backend suite now contains 290 tests; the Postman collection contains 56 requests.

### Safety
- A successful test request is required before Gemini is activated. The UI warns that this prototype has no login/roles and should not be exposed to untrusted networks. The key must be entered again after backend restart.

## [0.11.0] — 2026-11-30

### Added
- Explicit `run.sh --demo` / `run.bat --demo` launch path for the synthetic cyclone scenario. It prepares demo inventory and enables guarded AUTO only for that launch; MANUAL remains the normal default.
- Read-only `GET /api/system/status` with safe LLM configuration flags, provider health, dispatch gate/mode/pause and app version (never the API key).
- Top-bar AI/dispatch/feed status strip and explicit LLM/Rules badges in incident agent traces.
- One-command Linux and PowerShell release verification scripts, including an isolated API acceptance flow and deterministic Postman collection comparison.
- GitHub Actions CI workflow for backend pytest on Python 3.12 and frontend production build.
- Code-linked viva notes, architecture summary, limitations and 12 implementation-grounded questions.

### Changed
- Documentation now presents AUTO as the supervised automatic dispatch simulation with a severity threshold, pause switch and audit log. Physical dispatch remains simulated only.
- Application version exposed through `/health` and `/api/system/status`, and shown in the sidebar footer.
- Backend suite contained 285 tests; the generated Postman collection contained 54 requests.

### Safety and verification
- Normal startup remains MANUAL; `RESQ_ALLOW_AUTO_DISPATCH` defaults to false.
- No API keys or new dependencies are included. LLM use remains optional and advisory.
- The usability-review form remains unfilled pending real sessions with three classmates. Live-provider LLM screenshots and manual online/offline browser checks are not claimed as completed.
