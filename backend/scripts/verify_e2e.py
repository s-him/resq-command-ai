"""In-process release acceptance flow using an isolated temporary SQLite database."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

# Do not call public feeds or a real LLM during this deterministic acceptance run.
os.environ["RESQ_ALERT_AUTO_SYNC_ENABLED"] = "false"
os.environ["LLM_ENABLED"] = "false"
os.environ.pop("LLM_API_KEY", None)
os.environ.pop("LLM_PROVIDER", None)
os.environ.pop("LLM_BASE_URL", None)
os.environ.pop("LLM_MODEL", None)
os.environ.pop("RESQ_GEMINI_ACCOUNTS", None)
os.environ["RESQ_ALLOW_AUTO_DISPATCH"] = "true"

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.main import app  # noqa: E402
from app import main as main_module  # noqa: E402
from app.database import init_database  # noqa: E402


def pass_check(label: str, condition: bool, detail: str = "") -> None:
    if not condition:
        suffix = f" — {detail}" if detail else ""
        print(f"FAIL: {label}{suffix}", flush=True)
        raise SystemExit(1)
    suffix = f" — {detail}" if detail else ""
    print(f"PASS: {label}{suffix}", flush=True)


def main() -> None:
    main_module.ALERT_AUTO_SYNC_ENABLED = False
    with tempfile.TemporaryDirectory(prefix="resq-release-verify-") as temp_dir:
        temp_root = Path(temp_dir)
        config.DATABASE_PATH = temp_root / "approval-flow.sqlite3"

        with TestClient(app) as client:
            resource = client.post(
                "/api/resources",
                json={
                    "resource_type": "ambulance",
                    "name": "VERIFY ONLY Ambulance Pool",
                    "quantity_available": 2,
                    "location": "Synthetic verification depot",
                    "availability_status": "available",
                },
            )
            pass_check("create verification inventory", resource.status_code == 201, resource.text[:240])

            incident = client.post(
                "/api/incidents",
                json={
                    "hazard_type": "building_collapse",
                    "description": "SIMULATED verification incident; possible trapped people need medical support.",
                    "location": "Synthetic verification ward",
                    "reported_at": "2026-11-30T10:00:00+05:30",
                    "people_affected": 120,
                    "help_needed": ["medical"],
                },
            )
            pass_check("create incident", incident.status_code == 201, incident.text[:240])
            incident_id = incident.json()["id"]

            rec_one = client.post(f"/api/incidents/{incident_id}/recommendation")
            rec_two = client.post(f"/api/incidents/{incident_id}/recommendation")
            pass_check("create first recommendation", rec_one.status_code == 201, rec_one.text[:240])
            pass_check("create competing recommendation", rec_two.status_code == 201, rec_two.text[:240])
            rec_one_id = rec_one.json()["id"]
            rec_two_id = rec_two.json()["id"]
            ambulance_items = [
                item for item in rec_one.json().get("items", [])
                if item.get("resource_type") == "ambulance"
            ]
            pass_check("recommendation uses the test stock", bool(ambulance_items), "expected ambulance allocation")

            approved = client.post(
                f"/api/recommendations/{rec_one_id}/decision",
                json={"decision": "approved", "note": "Release verification approval."},
            )
            pass_check("approve first recommendation", approved.status_code == 200, approved.text[:240])

            stale = client.post(
                f"/api/recommendations/{rec_two_id}/decision",
                json={"decision": "approved", "note": "Must fail against the now-reserved stock."},
            )
            pass_check("stale approval returns HTTP 409", stale.status_code == 409, stale.text[:240])
            pending = client.get(f"/api/recommendations/{rec_two_id}")
            pass_check(
                "stale recommendation stays pending",
                pending.status_code == 200 and pending.json().get("status") == "pending",
                pending.text[:240],
            )

            # A fresh DB isolates cyclone scenario inventory and virtual dispatch
            # from the deliberately depleted approval test pool above.
            config.DATABASE_PATH = temp_root / "auto-demo.sqlite3"
            init_database()
            dispatch = client.patch(
                "/api/dispatch/settings",
                json={"mode": "auto", "paused": False, "minimum_severity": "High"},
            )
            pass_check("enable guarded AUTO for demo", dispatch.status_code == 200 and dispatch.json().get("mode") == "auto", dispatch.text[:240])

            demo = client.post("/api/demo/simulate", json={"scenario": "cyclone"})
            demo_body = demo.json() if demo.status_code == 201 else {}
            pass_check("run cyclone scenario in AUTO", demo.status_code == 201, demo.text[:240])
            pass_check(
                "AUTO cyclone creates virtual assignments",
                demo_body.get("dispatch_mode") == "auto" and demo_body.get("dispatched_count", 0) > 0,
                demo_body.get("message", "no demo message"),
            )

            status_response = client.get("/api/system/status")
            status_body = status_response.json() if status_response.status_code == 200 else {}
            pass_check("read /api/system/status", status_response.status_code == 200, status_response.text[:240])
            pass_check(
                "system status reports guarded AUTO and disabled LLM",
                status_body.get("auto_dispatch_allowed") is True
                and status_body.get("dispatch_mode") == "AUTO"
                and status_body.get("llm_enabled") is False
                and status_body.get("llm_configured") is False,
                str(status_body),
            )

    print("PASS: all in-process release acceptance checks completed", flush=True)


if __name__ == "__main__":
    main()
