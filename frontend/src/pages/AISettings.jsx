import React, { useEffect, useState } from "react";
import Icon from "../components/common/Icon";
import { useData } from "../context/DataContext";
import { useToast } from "../context/ToastContext";
import { clearGeminiConfiguration, configureGemini } from "../services/llmSettingsService";

const DEFAULT_MODEL = "gemini-3.8-flash";

export default function AISettings() {
  const { systemStatus, refreshAll } = useData();
  const toast = useToast();
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState(DEFAULT_MODEL);
  const [showKey, setShowKey] = useState(false);
  const [saving, setSaving] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const configured = Boolean(systemStatus?.llm_configured);
  const isGemini = systemStatus?.llm_provider === "gemini";

  useEffect(() => {
    if (systemStatus?.llm_model && isGemini) {
      setModel(systemStatus.llm_model);
    }
  }, [systemStatus?.llm_model, systemStatus?.llm_provider, configured, isGemini]);

  async function handleSave(event) {
    event.preventDefault();
    setError("");
    setMessage("");
    if (!apiKey.trim()) {
      setError("Enter your Gemini API key first.");
      return;
    }
    setSaving(true);
    try {
      const result = await configureGemini({ api_key: apiKey.trim(), model: model.trim() || DEFAULT_MODEL });
      setApiKey("");
      setShowKey(false);
      setMessage(result.message);
      toast({ type: "success", title: "Gemini connected", message: "The LLM is active for new agent runs." });
      await refreshAll();
    } catch (requestError) {
      setError(requestError.message || "Gemini connection failed. Check the key and model.");
    } finally {
      setSaving(false);
    }
  }

  async function handleClear() {
    setError("");
    setMessage("");
    setClearing(true);
    try {
      const result = await clearGeminiConfiguration();
      setMessage(result.message);
      toast({ type: "success", title: "In-memory Gemini key cleared" });
      await refreshAll();
    } catch (requestError) {
      setError(requestError.message || "Could not clear the Gemini configuration.");
    } finally {
      setClearing(false);
    }
  }

  return (
    <div className="page-stack">
      <section className="page-hero">
        <div>
          <h2 className="page-heading">AI Provider Settings</h2>
          <p className="page-subheading">Connect Gemini to the existing five-agent advisory pipeline.</p>
        </div>
        <div className="page-hero-actions">
          <span className={`status-badge ${systemStatus?.llm_enabled && configured ? "status-available" : "status-pending"}`}>
            <Icon name={systemStatus?.llm_enabled && configured ? "checkCircle" : "cpu"} size={13} />
            {systemStatus?.llm_enabled && configured ? "LLM enabled" : "Rules fallback active"}
          </span>
        </div>
      </section>

      <section className="surface-card ai-provider-card">
        <div className="panel-header">
          <div>
            <h3 className="section-title">Google Gemini</h3>
            <p className="section-subtitle">
              Add a Gemini API key from Google AI Studio. Saving performs a small live connection test before enabling Gemini.
            </p>
          </div>
          <span className="ai-provider-mark"><Icon name="flask" size={20} /></span>
        </div>

        <div className="ai-current-status">
          <div><span className="ai-status-label">Provider</span><strong>{systemStatus?.llm_provider || "Not configured"}</strong></div>
          <div><span className="ai-status-label">Model</span><strong>{systemStatus?.llm_model || "—"}</strong></div>
          <div><span className="ai-status-label">Credential</span><strong>{isGemini && configured ? "Configured · hidden" : "Not configured for Gemini"}</strong></div>
        </div>

        <form className="ai-settings-form" onSubmit={handleSave}>
          <label className="form-field">
            <span className="form-label">Gemini API key</span>
            <div className="ai-secret-input">
              <input
                type={showKey ? "text" : "password"}
                value={apiKey}
                onChange={(event) => setApiKey(event.target.value)}
                placeholder="Paste your Gemini API key"
                autoComplete="new-password"
                autoCapitalize="none"
                spellCheck="false"
                required
                minLength={16}
                maxLength={512}
              />
              <button type="button" className="icon-btn" onClick={() => setShowKey((value) => !value)} aria-label={showKey ? "Hide API key" : "Show API key"}>
                <Icon name={showKey ? "eyeOff" : "eye"} size={16} />
              </button>
            </div>
            <span className="form-hint">The key is sent to the backend over your configured API connection. It is never sent back to the page.</span>
          </label>

          <label className="form-field">
            <span className="form-label">Gemini model</span>
            <input
              type="text"
              value={model}
              onChange={(event) => setModel(event.target.value)}
              placeholder={DEFAULT_MODEL}
              autoComplete="off"
              required
              minLength={3}
              maxLength={100}
            />
            <span className="form-hint">Default: {DEFAULT_MODEL}. Use a model name enabled for your Gemini API key.</span>
          </label>

          {error && <div className="ai-settings-message is-error" role="alert"><Icon name="alertCircle" size={16} />{error}</div>}
          {message && <div className="ai-settings-message is-success" role="status"><Icon name="checkCircle" size={16} />{message}</div>}

          <div className="ai-settings-actions">
            <button type="submit" className="btn btn-primary" disabled={saving || !apiKey.trim()}>
              <Icon name={saving ? "refresh" : "activity"} size={16} className={saving ? "spin" : ""} />
              <span>{saving ? "Testing and saving..." : "Test connection & save"}</span>
            </button>
            {isGemini && (
              <button type="button" className="btn btn-secondary" onClick={handleClear} disabled={clearing || saving}>
                <Icon name="x" size={15} />
                <span>{clearing ? "Clearing..." : "Clear Gemini key"}</span>
              </button>
            )}
          </div>
        </form>
      </section>

      <section className="ai-security-note" role="note">
        <Icon name="shield" size={18} />
        <div>
          <strong>Credential handling</strong>
          <p>The key is kept only in backend process memory. It is not written to a file, database, or browser storage, and is forgotten when the backend restarts. Enter it again after a restart. Do not expose this unauthenticated prototype to an untrusted network.</p>
        </div>
      </section>

      <section className="surface-card ai-provider-help">
        <h3 className="section-title">How to get a Gemini API key</h3>
        <ol>
          <li>Open <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer">Google AI Studio API keys</a>.</li>
          <li>Create or copy a key for a project with Gemini API access.</li>
          <li>Paste it above and select a model available to that key.</li>
          <li>Choose <strong>Test connection &amp; save</strong>. New agent runs will then use Gemini; older saved traces are unchanged.</li>
        </ol>
        <p className="text-muted">Gemini usage may be subject to Google quotas and billing for your project. The LLM remains advisory; severity scoring, priority, stock validation and dispatch safeguards stay rule-based.</p>
      </section>
    </div>
  );
}
