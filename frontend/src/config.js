/**
 * Backend address configuration (single place to change it).
 *
 * Defaults to same-origin requests (Vite proxies /api locally; Vercel routes
 * requests to the FastAPI app). Override only when using a separate API host:
 *   VITE_API_BASE_URL=https://api.example.com
 */
const configuredApiBaseUrl = import.meta.env?.VITE_API_BASE_URL;

// An explicitly empty value uses same-origin requests (Vite proxies /api locally).
// Undefined keeps the production/default API origin.
export const API_BASE_URL = (
  configuredApiBaseUrl === undefined
    ? "http://127.0.0.1:8000"
    : configuredApiBaseUrl
).replace(/\/$/, "");

