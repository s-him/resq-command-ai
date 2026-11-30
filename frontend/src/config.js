/**
 * Backend address configuration (single place to change it).
 *
 * Defaults to same-origin requests (Vite proxies /api locally; Vercel routes
 * requests to the FastAPI app). Override only when using a separate API host:
 *   VITE_API_BASE_URL=https://api.example.com
 */
const configuredApiBaseUrl = import.meta.env?.VITE_API_BASE_URL;

// Same-origin is the safe default for both local Vite (which proxies /api)
// and Vercel (which routes /api to the FastAPI function). A localhost URL in
// a production bundle points at the visitor's own computer, not our server.
export const API_BASE_URL = (configuredApiBaseUrl ?? "").replace(/\/$/, "");

