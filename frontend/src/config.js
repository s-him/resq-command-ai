/**
 * Backend address configuration (single place to change it).
 *
 * Defaults to the local FastAPI server on port 8000.
 * You can override this by creating a `frontend/.env` file with:
 *   VITE_API_BASE_URL=http://127.0.0.1:8000
 */
const configuredApiBaseUrl = import.meta.env?.VITE_API_BASE_URL;

// An explicitly empty value uses same-origin requests (Vite proxies /api locally).
// Undefined keeps the production/default API origin.
export const API_BASE_URL = (
  configuredApiBaseUrl === undefined
    ? "http://127.0.0.1:8000"
    : configuredApiBaseUrl
).replace(/\/$/, "");

