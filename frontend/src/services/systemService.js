import { expectObject, request } from "./apiClient.js";

/** GET /api/system/status -> safe runtime status (never includes credentials). */
export async function getSystemStatus() {
  return expectObject(
    await request("/api/system/status"),
    "/api/system/status",
    ["llm_enabled", "llm_configured", "feed_providers", "dispatch_mode", "app_version"]
  );
}
