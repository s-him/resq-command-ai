"""Tests for the safe aggregate system-status endpoint."""

import pytest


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


def test_gemini_configuration_is_verified_and_never_returned(client, monkeypatch):
    from app.routers import system as system_router

    secret = "AIza-gemini-test-secret-never-return-this"
    monkeypatch.setattr(system_router, "_verify_gemini_connection", lambda api_key, model: None)

    configured = client.post(
        "/api/system/llm/gemini",
        json={"api_key": secret, "model": "gemini-4-hydrogen"},
    )

    assert configured.status_code == 200, configured.text
    assert secret not in configured.text
    assert configured.json()["storage"] == "backend-memory-until-restart"
    status = client.get("/api/system/status")
    assert status.status_code == 200
    assert status.json()["llm_enabled"] is True
    assert status.json()["llm_configured"] is True
    assert status.json()["llm_provider"] == "gemini"
    assert status.json()["llm_model"] == "gemini-4-hydrogen"
    assert secret not in status.text


def test_gemini_configuration_does_not_save_key_when_connection_fails(client, monkeypatch):
    from app.routers import system as system_router
    from app.llm.client import LLMRequestError

    secret = "AIza-gemini-test-invalid-secret"

    def failed_connection(api_key, model):
        raise LLMRequestError("provider returned an error")

    monkeypatch.setattr(system_router, "_verify_gemini_connection", failed_connection)
    response = client.post(
        "/api/system/llm/gemini",
        json={"api_key": secret, "model": "gemini-4-hydrogen"},
    )

    assert response.status_code == 502
    assert secret not in response.text
    status = client.get("/api/system/status").json()
    assert status["llm_enabled"] is False
    assert status["llm_configured"] is False


def test_clear_gemini_configuration_forgets_in_memory_key(client, monkeypatch):
    from app.config import set_runtime_llm_settings

    set_runtime_llm_settings(
        {
            "enabled": True,
            "configured": True,
            "provider": "gemini",
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
            "api_key": "AIza-gemini-test-secret",
            "model": "gemini-4-hydrogen",
        }
    )

    cleared = client.delete("/api/system/llm/gemini")

    assert cleared.status_code == 200
    assert cleared.json()["configured"] is False
    status = client.get("/api/system/status").json()
    assert status["llm_enabled"] is False
    assert status["llm_configured"] is False


def test_gemini_connection_probe_uses_low_thinking_for_fast_health_check(monkeypatch):
    from app.routers import system as system_router

    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": '{"connected":true}'}]}}]}

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, *, headers, json):
            captured["body"] = json
            return FakeResponse()

    monkeypatch.setattr(system_router.httpx, "Client", FakeClient)
    system_router._verify_gemini_connection("AIza-test-key-never-returned", "gemini-3.8-flash")

    assert captured["body"]["generationConfig"]["thinkingConfig"]["thinkingLevel"] == "LOW"
    assert captured["body"]["generationConfig"]["maxOutputTokens"] == 8


def test_public_demo_blocks_external_sync_and_gemini_configuration(client, monkeypatch):
    monkeypatch.setenv("RESQ_PUBLIC_DEMO_MODE", "true")

    sync = client.post("/api/alerts/sync", json={"sources": ["gdacs"]})
    gemini = client.post(
        "/api/system/llm/gemini",
        json={"api_key": "AIza-public-demo-test-key-never-save", "model": "gemini-3.5-flash-lite"},
    )
    dispatch_settings = client.patch("/api/dispatch/settings", json={"mode": "auto"})

    assert sync.status_code == 403
    assert gemini.status_code == 403
    assert dispatch_settings.status_code == 403
    assert "public demo" in sync.json()["detail"].lower()


def test_public_demo_seeds_synthetic_scenarios_for_empty_function_instance(monkeypatch):
    from app import demo_service
    from app import incident_repository
    from app import main as main_module

    monkeypatch.setenv("RESQ_PUBLIC_DEMO_MODE", "true")
    monkeypatch.setattr(incident_repository, "list_incidents", lambda: [])
    seeded = []
    monkeypatch.setattr(demo_service, "run_demo_scenario", seeded.append)

    main_module._seed_public_demo_if_empty()

    assert seeded == ["cyclone", "flood", "earthquake"]


def test_public_demo_does_not_reseed_nonempty_instance(monkeypatch):
    from app import demo_service
    from app import incident_repository
    from app import main as main_module

    monkeypatch.setenv("RESQ_PUBLIC_DEMO_MODE", "true")
    monkeypatch.setattr(incident_repository, "list_incidents", lambda: [object()])
    monkeypatch.setattr(demo_service, "run_demo_scenario", lambda scenario: pytest.fail("unexpected reseed"))

    main_module._seed_public_demo_if_empty()


def test_system_status_exposes_pool_metadata_but_never_account_secrets(client, monkeypatch):
    import json

    first = "AIza-account-one-secret-123456789"
    second = "AIza-account-two-secret-123456789"
    monkeypatch.setenv("RESQ_GEMINI_ACCOUNTS", json.dumps([
        {"label": "Personal account A", "api_key": first, "model": "gemini-3.8-flash"},
        {"label": "Personal account B", "api_key": second, "model": "gemini-3.8-flash"},
    ]))

    response = client.get("/api/system/status")
    assert response.status_code == 200
    body = response.json()
    assert body["llm_enabled"] is True
    assert body["llm_configured"] is True
    assert body["llm_account_count"] == 2
    assert [item["label"] for item in body["llm_accounts"]] == ["Personal account A", "Personal account B"]
    assert first not in response.text and second not in response.text
    assert "api_key" not in response.text


def test_visitor_ai_mode_is_request_scoped_and_never_global(client, monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LLM_API_KEY", "sk-test-key-for-visitor-mode")
    monkeypatch.setenv("LLM_MODEL", "test-model")

    rules = client.get("/api/system/status", headers={"X-ResQ-AI-Mode": "rules"})
    automatic = client.get("/api/system/status", headers={"X-ResQ-AI-Mode": "auto"})
    default = client.get("/api/system/status")

    assert rules.status_code == automatic.status_code == default.status_code == 200
    assert rules.json()["llm_enabled"] is False
    assert automatic.json()["llm_enabled"] is True
    assert default.json()["llm_enabled"] is True


def test_invalid_visitor_ai_mode_safely_defaults_to_auto(client, monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LLM_API_KEY", "sk-test-key-for-visitor-mode")

    response = client.get("/api/system/status", headers={"X-ResQ-AI-Mode": "disable-everything"})

    assert response.status_code == 200
    assert response.json()["llm_enabled"] is True
def test_gemini_configuration_rejects_remote_clients():
    from fastapi import HTTPException
    from starlette.requests import Request
    from app.routers.system import _require_local_client

    remote_req = Request({"type": "http", "client": ("203.0.113.10", 54321), "headers": []})
    with pytest.raises(HTTPException) as raised:
        _require_local_client(remote_req)
    assert raised.value.status_code == 403

    for local_host in ("127.0.0.1", "::1", "localhost", "testclient"):
        local_req = Request({"type": "http", "client": (local_host, 54321), "headers": []})
        _require_local_client(local_req)

    missing_client_req = Request({"type": "http", "headers": []})
    with pytest.raises(HTTPException) as missing_client:
        _require_local_client(missing_client_req)
    assert missing_client.value.status_code == 403


def test_runtime_gemini_key_overrides_and_restores_env_account_pool(client, monkeypatch):
    import json
    from app.config import get_llm_settings
    from app.llm.client import _select_credentials
    from app.routers import system as system_router

    pool_key = "AIza-env-pool-secret-key-123456789"
    runtime_key = "AIza-local-runtime-override-key-987654"
    monkeypatch.setenv("RESQ_GEMINI_ACCOUNTS", json.dumps([
        {"label": "Env Pool A", "api_key": pool_key, "model": "gemini-3.8-flash"},
    ]))
    monkeypatch.setattr(system_router, "_verify_gemini_connection", lambda api_key, model: None)

    saved = client.post(
        "/api/system/llm/gemini",
        json={"api_key": runtime_key, "model": "gemini-2.5-flash"},
    )
    assert saved.status_code == 200
    active_creds = _select_credentials(get_llm_settings())
    assert active_creds == [{"api_key": runtime_key, "model": "gemini-2.5-flash"}]
    status_during = client.get("/api/system/status").json()
    assert status_during["llm_credential_source"] == "runtime"
    assert status_during["llm_accounts"] == []
    assert status_during["llm_model"] == "gemini-2.5-flash"

    cleared = client.delete("/api/system/llm/gemini")
    assert cleared.status_code == 200
    restored_creds = _select_credentials(get_llm_settings())
    assert restored_creds[0]["api_key"] == pool_key
    status_after = client.get("/api/system/status").json()
    assert status_after["llm_credential_source"] == "environment"
    assert status_after["llm_account_count"] == 1
