import { expectObject, request } from "./apiClient.js";

export async function configureGemini({ api_key, model }) {
  return expectObject(
    await request("/api/system/llm/gemini", {
      method: "POST",
      body: { api_key, model },
    }),
    "Gemini configuration",
    ["configured", "enabled", "provider", "model", "storage"]
  );
}

export async function clearGeminiConfiguration() {
  return expectObject(
    await request("/api/system/llm/gemini", { method: "DELETE" }),
    "Gemini configuration reset",
    ["configured", "enabled", "message"]
  );
}
