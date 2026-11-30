"""Tests for the safe aggregate system-status endpoint."""


def test_system_status_defaults_to_rules_manual_and_no_key(client, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("LLM_ENABLED", "false")
    monkeypatch.delenv("RESQ_ALLOW_AUTO_DISPATCH", raising=False)

    response = client.get("/api/system/status")

    assert response.status_code == 200
    body = response.json()
    assert body["llm_enabled"] is False
    assert body["llm_configured"] is False
    assert body["auto_dispatch_allowed"] is False
    assert body["dispatch_mode"] == "MANUAL"
    assert body["dispatch_paused"] is False
    assert body["app_version"] == client.get("/health").json()["version"]
    assert {item["source"] for item in body["feed_providers"]} == {"gdacs", "usgs"}
    assert all(item["status"] in {"ok", "offline", "unknown"} for item in body["feed_providers"])
    assert "api_key" not in body


def test_system_status_reports_llm_and_auto_flags_without_leaking_key(client, monkeypatch):
    secret = "sk-status-test-must-never-be-returned"
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LLM_API_KEY", secret)
    monkeypatch.setenv("LLM_MODEL", "status-test-model")
    monkeypatch.setenv("RESQ_ALLOW_AUTO_DISPATCH", "true")

    changed = client.patch("/api/dispatch/settings", json={"mode": "auto"})
    assert changed.status_code == 200, changed.text

    response = client.get("/api/system/status")

    assert response.status_code == 200
    body = response.json()
    assert body["llm_enabled"] is True
    assert body["llm_configured"] is True
    assert body["llm_model"] == "status-test-model"
    assert body["auto_dispatch_allowed"] is True
    assert body["dispatch_mode"] == "AUTO"
    assert body["dispatch_paused"] is False
    assert secret not in response.text
    assert "api_key" not in body
