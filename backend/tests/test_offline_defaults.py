"""Offline-demo and human-review defaults. Run with: pytest"""

import os
import subprocess
import sys
from pathlib import Path

from app import config

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _clean_env(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("RESQ_", "LLM_"))}
    env["RELIEF_DATABASE_PATH"] = str(tmp_path / "offline.db")
    return env


def test_background_feed_sync_defaults_to_off(tmp_path):
    result = subprocess.run(
        [sys.executable, "-c", "import app.config as c; print(c.ALERT_AUTO_SYNC_ENABLED)"],
        cwd=BACKEND_DIR,
        env=_clean_env(tmp_path),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"


def test_default_startup_opens_no_outgoing_connections(tmp_path):
    code = """
import socket, time, urllib.request
external_calls = []
original_connect = socket.socket.connect
def spy_connect(self, address, *args, **kwargs):
    host = address[0] if isinstance(address, tuple) and address else str(address)
    if host not in {"127.0.0.1", "::1", "localhost"}:
        external_calls.append(address)
    return original_connect(self, address, *args, **kwargs)
socket.socket.connect = spy_connect

def forbid_urlopen(*args, **kwargs):
    raise AssertionError(f"Unexpected HTTP fetch on startup: {args}")
urllib.request.urlopen = forbid_urlopen

from app import alert_service
sync_calls = []
orig_sync = alert_service.sync_sources
def spy_sync(*args, **kwargs):
    sync_calls.append((args, kwargs))
    return orig_sync(*args, **kwargs)
alert_service.sync_sources = spy_sync

from fastapi.testclient import TestClient
from app.main import app
with TestClient(app) as client:
    assert client.get("/health").status_code == 200
    sources = client.get("/api/alerts/sources").json()
    assert isinstance(sources, list) and len(sources) >= 2
    assert all(s["automatic_sync_enabled"] is False for s in sources)
    time.sleep(1.0)
print("EXTERNAL_CONNECTIONS", len(external_calls), "SYNC_CALLS", len(sync_calls))
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_DIR,
        env=_clean_env(tmp_path),
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stderr
    assert "EXTERNAL_CONNECTIONS 0 SYNC_CALLS 0" in result.stdout


def test_auto_dispatch_defaults_to_disallowed_and_manual(client, monkeypatch):
    monkeypatch.delenv("RESQ_ALLOW_AUTO_DISPATCH", raising=False)
    assert config.auto_dispatch_allowed() is False
    settings = client.get("/api/dispatch/settings").json()
    assert settings["auto_allowed"] is False and settings["mode"] == "manual"
    response = client.patch("/api/dispatch/settings", json={"mode": "auto"})
    assert response.status_code == 409


def test_demo_scenario_works_without_feeds_and_leaves_recommendations_pending(client, monkeypatch):
    from app import alert_service
    import urllib.request

    def forbidden(*args, **kwargs):
        raise AssertionError("demo scenario must not contact GDACS or USGS")

    monkeypatch.setattr(alert_service, "sync_sources", forbidden)
    monkeypatch.setattr(urllib.request, "urlopen", forbidden)

    response = client.post("/api/demo/simulate", json={"scenario": "flood"})

    assert response.status_code == 201, response.text
    assert client.get("/api/response-plans").json()["plans"] == []
    assert client.get("/api/dispatch/settings").json()["mode"] == "manual"
