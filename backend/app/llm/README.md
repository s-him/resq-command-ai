# Optional LLM provider

The incident-agent pipeline uses a small `httpx` client for providers exposing
an OpenAI-compatible `POST /chat/completions` endpoint. LLM use is disabled by
default. If it is disabled, misconfigured, times out, returns non-JSON, or
returns JSON that fails Pydantic validation, the agent falls back to existing
deterministic code.

The model only adds advisory classification/narrative suggestions. Rule-based
severity, priority ordering, distance-aware inventory matching, validation,
operator review and dispatch safeguards remain authoritative.

## Gemini from the AI Settings page

The local React app exposes **AI Settings**. Submit a Gemini API key and model to
`POST /api/system/llm/gemini`; the backend makes one small structured-output request
to verify it before activating the provider. The configuration uses Google's
OpenAI-compatible endpoint:

`https://generativelanguage.googleapis.com/v1beta/openai/chat/completions`

Gemini authenticates this compatibility endpoint with `Authorization: Bearer ...`.
The LLM client sends JSON Schema response formatting for Gemini, then validates the
response with Pydantic just like the other provider path.

Keys submitted in the UI are process-memory-only. They are not persisted in files,
SQLite or browser storage and are cleared when the backend stops. `GET
/api/system/status` exposes only the configured/enabled flags and model, not the key.
The app has no login/roles, so keep it on trusted localhost and do not expose the
settings route to untrusted users.


## Platform-owned Gemini account pool

For a deployment-owned pool, configure `RESQ_GEMINI_ACCOUNTS` as a JSON array in
the backend's server-side environment (never in `VITE_*` variables or source):

```json
[
  {"label": "Personal account A", "api_key": "YOUR_KEY_A", "model": "gemini-3.8-flash"},
  {"label": "Personal account B", "api_key": "YOUR_KEY_B", "model": "gemini-3.8-flash"}
]
```

Each entry should use a key from an independently managed Google account/project.
The backend rotates its starting credential between requests and retries another
configured account after HTTP 401, 403, 429 or 503. Other errors are returned
without retry. Status exposes only labels/models/count, never key material. On
serverless hosting the pool is loaded from deployment environment variables at
cold start; it is not written to ephemeral process memory. Account rotation is
for resilience and legitimate capacity management, not quota circumvention.
