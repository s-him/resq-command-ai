import React, { useEffect, useState } from "react";
import Icon from "../components/common/Icon";
import { useData } from "../context/DataContext";
import { useToast } from "../context/ToastContext";
import { clearGeminiConfiguration, configureGemini } from "../services/llmSettingsService";
import { getVisitorAiMode, setVisitorAiMode } from "../services/apiClient";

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
  const [aiMode, setAiMode] = useState(getVisitorAiMode);

  const configured = Boolean(systemStatus?.llm_configured);
  const visitorRulesOnly = aiMode === "rules";
  const llmAvailable = Boolean(systemStatus?.llm_enabled && configured);
  const isGemini = systemStatus?.llm_provider === "gemini";
  const platformAccounts = Array.isArray(systemStatus?.llm_accounts) ? systemStatus.llm_accounts : [];
  const platformManaged = systemStatus?.llm_credential_source === "environment";
  const publicDemoMode = import.meta.env.VITE_PUBLIC_DEMO_MODE === "true";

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
          <span className={`status-badge ${visitorRulesOnly || !llmAvailable ? "status-pending" : "status-available"}`}>
            <Icon name={visitorRulesOnly || !llmAvailable ? "cpu" : "checkCircle"} size={13} />
            {visitorRulesOnly ? "Rules only for this browser" : llmAvailable ? "LLM active in Auto mode" : "Rules fallback active"}
          </span>
        </div>
      </section>

      <section className="surface-card ai-provider-card">
        <div className="panel-header">
          <div>
            <h3 className="section-title">Your AI mode</h3>
            <p className="section-subtitle">This preference applies only to this browser profile. It does not change settings for other visitors.</p>
          </div>
        </div>
        <div className="ai-settings-actions" role="group" aria-label="Choose your AI mode">
          <button type="button" className={`btn ${aiMode === "auto" ? "btn-primary" : "btn-secondary"}`} aria-pressed={aiMode === "auto"} onClick={() => { setVisitorAiMode("auto"); setAiMode("auto"); refreshAll(); toast({ type: "success", title: "AI-assisted mode enabled", message: "New requests use Gemini when configured, with automatic rules fallback." }); }}>AI-assisted (Auto)</button>
          <button type="button" className={`btn ${aiMode === "rules" ? "btn-primary" : "btn-secondary"}`} aria-pressed={aiMode === "rules"} onClick={() => { setVisitorAiMode("rules"); setAiMode("rules"); refreshAll(); toast({ type: "success", title: "Rules-only mode enabled", message: "Your new requests will not call the LLM." }); }}>Rules only</button>
        </div>
        <p className="form-hint">Auto uses the configured LLM when available and falls back to deterministic rules on failure. Rules only disables LLM calls for your requests. Existing agent traces are not changed.</p>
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
          <div><span className="ai-status-label">Platform accounts</span><strong>{platformAccounts.length > 0 ? `${platformAccounts.length} configured` : (isGemini && configured ? "1 local" : "0 configured")}</strong></div>
        </div>

        <div className="ai-account-pool">
          <div className="ai-account-pool-heading">
            <div><h4>Platform Gemini account pool</h4><p>Private credentials managed by the ResQ deployment owner.</p></div>
            <span className={`status-badge ${platformAccounts.length ? "status-available" : "status-pending"}`}>{platformAccounts.length ? `${platformAccounts.length} configured` : "Not configured"}</span>
          </div>
          {platformAccounts.length > 0 ? (
            <div className="ai-account-list">
              {platformAccounts.map((account) => (
                <div className="ai-account-row" key={account.id}>
                  <span className="ai-account-icon"><Icon name="cpu" size={15} /></span>
                  <div><strong>{account.label}</strong><span>{account.model} · {account.source === "environment" ? "Server environment" : "Runtime credential"}</span></div>
                  <span className="ai-account-state"><Icon name="checkCircle" size={14} /> Configured</span>
                </div>
              ))}
            </div>
          ) : (
            <p className="ai-account-empty">No platform-owned account pool is configured on this deployment yet.</p>
          )}
          {platformManaged && <p className="form-hint">Credentials are loaded from the server-only RESQ_GEMINI_ACCOUNTS environment variable. Secret values are never returned to this page.</p>}
        </div>

        {publicDemoMode && <div className="ai-settings-message is-error" role="note"><Icon name="info" size={16} />Local credential changes are disabled on the public demo. Platform-owned accounts are supplied securely by the deployment owner.</div>}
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
                disabled={publicDemoMode}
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
              disabled={publicDemoMode}
              minLength={3}
              maxLength={100}
            />
            <span className="form-hint">Default: {DEFAULT_MODEL}. Use a model name enabled for your Gemini API key.</span>
          </label>

          {error && <div className="ai-settings-message is-error" role="alert"><Icon name="alertCircle" size={16} />{error}</div>}
          {message && <div className="ai-settings-message is-success" role="status"><Icon name="checkCircle" size={16} />{message}</div>}

          <div className="ai-settings-actions">
            <button type="submit" className="btn btn-primary" disabled={publicDemoMode || saving || !apiKey.trim()}>
              <Icon name={saving ? "refresh" : "activity"} size={16} className={saving ? "spin" : ""} />
              <span>{saving ? "Testing and saving..." : "Test connection & save"}</span>
            </button>
            {isGemini && configured && !platformManaged && (
              <button type="button" className="btn btn-secondary" onClick={handleClear} disabled={publicDemoMode || clearing || saving}>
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
          <p>Platform account keys are loaded from server-side environment configuration and never returned to the browser. The single-key form below is for a trusted local operator session and remains process-memory-only. Do not add secrets to frontend code, browser storage, Git, or chat.</p>
        </div>
      </section>

      <section className="surface-card ai-provider-help">
        <h3 className="section-title">How to get a Gemini API key</h3>
        <ol>
          <li>Open <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer">Google AI Studio API keys</a>.</li>
          <li>Create or copy a key for a project with Gemini API access.</li>
          <li>For a local test, paste one key above and select a model available to it.</li>
          <li>For the platform pool, configure <code>RESQ_GEMINI_ACCOUNTS</code> as a server-only environment variable on the deployment. Add one JSON entry per separately managed account/project, with <code>label</code>, <code>api_key</code>, and optional <code>model</code>.</li>
          <li>New agent runs rotate through the configured pool and retry another account after authentication, quota, or service-unavailable errors.</li>
        </ol>
        <p className="text-muted">Use independently managed Google accounts/projects with legitimate quota and billing arrangements. Account rotation is for availability and failover, not bypassing provider limits. The LLM remains advisory; severity scoring, priority, stock validation and dispatch safeguards stay rule-based.</p>
      </section>
    </div>
  );
}
