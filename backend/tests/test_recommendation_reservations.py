"""Atomic stale-stock approval and simulated reservation tests. Run with: pytest

A reservation is a simulated ledger row only. These tests also check that physical
`quantity_available` never changes and that no dispatch is reported.
"""

import sqlite3
import threading

import pytest

from app import config, migrations, recommendation_repository, reservations
from app.schemas import OperatorDecision


def _incident(client, suffix, people=150, help_needed=("medical",)):
    response = client.post(
        "/api/incidents",
        json={
            "hazard_type": "building_collapse",
            "description": f"Structural collapse report for reservation test {suffix}.",
            "location": f"Reservation Test District {suffix}",
            "reported_at": "2026-11-19T11:15:00+05:30",
            "people_affected": people,
            "help_needed": list(help_needed),
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _resource(client, resource_type, name, quantity):
    response = client.post(
        "/api/resources",
        json={
            "resource_type": resource_type,
            "name": name,
            "quantity_available": quantity,
            "location": "Test Depot",
            "availability_status": "available",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _recommendation(client, incident_id):
    response = client.post(f"/api/incidents/{incident_id}/recommendation")
    assert response.status_code == 201, response.text
    return response.json()


def _decide(client, recommendation_id, decision="approved", note=None):
    body = {"decision": decision}
    if note:
        body["note"] = note
    return client.post(f"/api/recommendations/{recommendation_id}/decision", json=body)


def _sql(query, params=()):
    connection = sqlite3.connect(config.DATABASE_PATH)
    try:
        rows = connection.execute(query, params).fetchall()
        connection.commit()
        return rows
    finally:
        connection.close()


def _inventory(client, resource_id):
    return next(item for item in client.get("/api/resources").json() if item["id"] == resource_id)


def _count(table, where="1=1", params=()):
    return _sql(f"SELECT COUNT(*) FROM {table} WHERE {where}", params)[0][0]


# --------------------------------------------------------------------- normal flow


def test_approval_reserves_stock_and_explains_it_is_not_a_dispatch(client):
    ambulance = _resource(client, "ambulance", "Ambulance Pool", 3)
    incident_id = _incident(client, "normal")
    recommendation = _recommendation(client, incident_id)
    assert recommendation["items"][0]["recommended_quantity"] == 2

    response = _decide(client, recommendation["id"], note="Checked by demo operator.")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["recommendation"]["status"] == "approved"
    assert body["stock_reserved"] is True
    assert body["dispatch_executed"] is False
    assert body["operator_identity_verified"] is False
    message = body["message"].lower()
    assert "reserved" in message and "nothing was dispatched" in message
    assert "not verified" in message

    held = body["recommendation"]["reservations"]
    assert [(r["resource_id"], r["quantity"], r["status"]) for r in held] == [
        (ambulance["id"], 2, "active")
    ]

    inventory = _inventory(client, ambulance["id"])
    assert inventory["quantity_available"] == 3  # physical stock untouched
    assert inventory["simulation_reserved_quantity"] == 2
    assert inventory["simulation_remaining_quantity"] == 1
    history = client.get(f"/api/incidents/{incident_id}/history").json()
    assert [entry["action"] for entry in history["action_history"]] == ["recommendation_approved"]


def test_generating_or_rejecting_a_recommendation_reserves_nothing(client):
    ambulance = _resource(client, "ambulance", "Ambulance Pool", 3)
    first = _recommendation(client, _incident(client, "generate"))
    assert _inventory(client, ambulance["id"])["simulation_reserved_quantity"] == 0
    assert _count("recommendation_reservations") == 0

    response = _decide(client, first["id"], "rejected", note="Not needed.")

    assert response.status_code == 200
    body = response.json()
    assert body["stock_reserved"] is False and body["dispatch_executed"] is False
    assert body["recommendation"]["reservations"] == []
    assert _count("recommendation_reservations") == 0
    assert _inventory(client, ambulance["id"])["simulation_reserved_quantity"] == 0


# --------------------------------------------------------------------- stale stock


def test_second_recommendation_for_the_same_units_is_blocked_with_a_clear_conflict(client):
    ambulance = _resource(client, "ambulance", "Ambulance Pool", 3)
    first = _recommendation(client, _incident(client, "A"))
    incident_two = _incident(client, "B")
    second = _recommendation(client, incident_two)  # generated while 3 were free
    assert second["items"][0]["recommended_quantity"] == 2

    assert _decide(client, first["id"]).status_code == 200
    blocked = _decide(client, second["id"])

    assert blocked.status_code == 409
    payload = blocked.json()
    assert payload["code"] == "insufficient_stock"
    assert payload["recommendation_id"] == second["id"]
    assert payload["recommendation_status"] == "pending"
    assert payload["conflicts"] == [
        {
            "resource_id": ambulance["id"],
            "resource_name": "Ambulance Pool",
            "requested_quantity": 2,
            "available_quantity": 1,
            "availability_status": "available",
        }
    ]
    assert "Ambulance Pool" in payload["detail"] and "still pending" in payload["detail"]

    # Nothing was partially written for the blocked recommendation.
    assert client.get(f"/api/recommendations/{second['id']}").json()["status"] == "pending"
    assert _count("recommendation_reservations", "recommendation_id = ?", (second["id"],)) == 0
    assert _count("action_history", "recommendation_id = ?", (second["id"],)) == 0
    assert _inventory(client, ambulance["id"])["simulation_reserved_quantity"] == 2


def test_stock_reduced_after_generation_blocks_approval(client):
    ambulance = _resource(client, "ambulance", "Ambulance Pool", 3)
    recommendation = _recommendation(client, _incident(client, "reduced"))
    _sql("UPDATE resources SET quantity_available = 1 WHERE id = ?", (ambulance["id"],))

    blocked = _decide(client, recommendation["id"])

    assert blocked.status_code == 409
    conflict = blocked.json()["conflicts"][0]
    assert (conflict["requested_quantity"], conflict["available_quantity"]) == (2, 1)
    assert client.get(f"/api/recommendations/{recommendation['id']}").json()["status"] == "pending"


def test_resource_marked_unavailable_after_generation_reports_zero_available(client):
    ambulance = _resource(client, "ambulance", "Ambulance Pool", 3)
    recommendation = _recommendation(client, _incident(client, "unavailable"))
    _sql("UPDATE resources SET availability_status = 'unavailable' WHERE id = ?", (ambulance["id"],))

    blocked = _decide(client, recommendation["id"])

    assert blocked.status_code == 409
    conflict = blocked.json()["conflicts"][0]
    assert conflict["available_quantity"] == 0
    assert conflict["availability_status"] == "unavailable"


def test_one_short_line_blocks_the_whole_approval_and_reserves_nothing(client):
    ambulance = _resource(client, "ambulance", "Ambulance Pool", 5)
    shelter = _resource(client, "shelter", "Community Shelter", 200)
    incident_id = _incident(client, "multi", people=150, help_needed=("medical", "shelter"))
    recommendation = _recommendation(client, incident_id)
    quantities = {item["resource_id"]: item["recommended_quantity"] for item in recommendation["items"]}
    assert quantities == {ambulance["id"]: 2, shelter["id"]: 150}

    _sql("UPDATE resources SET quantity_available = 10 WHERE id = ?", (shelter["id"],))
    blocked = _decide(client, recommendation["id"])

    assert blocked.status_code == 409
    conflicts = blocked.json()["conflicts"]
    # Only the short line is reported; the healthy ambulance line is not blamed...
    assert [c["resource_id"] for c in conflicts] == [shelter["id"]]
    assert (conflicts[0]["requested_quantity"], conflicts[0]["available_quantity"]) == (150, 10)
    # ...and it was NOT reserved either (all-or-nothing).
    assert _count("recommendation_reservations") == 0
    assert _inventory(client, ambulance["id"])["simulation_reserved_quantity"] == 0
    assert _count("action_history") == 0
    assert client.get(f"/api/recommendations/{recommendation['id']}").json()["status"] == "pending"


def test_all_short_lines_are_reported_together(client):
    ambulance = _resource(client, "ambulance", "Ambulance Pool", 5)
    shelter = _resource(client, "shelter", "Community Shelter", 200)
    recommendation = _recommendation(
        client, _incident(client, "both", people=150, help_needed=("medical", "shelter"))
    )
    _sql("UPDATE resources SET quantity_available = 1 WHERE id IN (?, ?)", (ambulance["id"], shelter["id"]))

    blocked = _decide(client, recommendation["id"])

    assert blocked.status_code == 409
    ids = {c["resource_id"] for c in blocked.json()["conflicts"]}
    assert ids == {ambulance["id"], shelter["id"]}


# ------------------------------------------------------------------------ rollback


def test_database_failure_during_approval_rolls_back_every_write(client):
    ambulance = _resource(client, "ambulance", "Ambulance Pool", 3)
    recommendation = _recommendation(client, _incident(client, "rollback"))
    # The history insert happens AFTER the reservation insert and status update, so
    # making it fail proves those earlier writes are rolled back.
    _sql(
        "CREATE TRIGGER fail_history BEFORE INSERT ON action_history "
        "BEGIN SELECT RAISE(ABORT, 'simulated failure'); END"
    )

    with pytest.raises(sqlite3.Error):
        _decide(client, recommendation["id"])

    assert _count("recommendation_reservations") == 0
    assert _count("action_history") == 0
    assert client.get(f"/api/recommendations/{recommendation['id']}").json()["status"] == "pending"
    assert _inventory(client, ambulance["id"])["simulation_reserved_quantity"] == 0

    _sql("DROP TRIGGER fail_history")
    retry = _decide(client, recommendation["id"])
    assert retry.status_code == 200
    assert _count("recommendation_reservations") == 1


# --------------------------------------------------------------- repeat / concurrent


def test_repeat_approval_does_not_duplicate_reservation_or_history(client):
    ambulance = _resource(client, "ambulance", "Ambulance Pool", 3)
    recommendation = _recommendation(client, _incident(client, "repeat"))

    assert _decide(client, recommendation["id"]).status_code == 200
    again = _decide(client, recommendation["id"])
    reject_after = _decide(client, recommendation["id"], "rejected")

    assert again.status_code == 409 and "already been approved" in again.json()["detail"]
    assert reject_after.status_code == 409
    assert _count("recommendation_reservations") == 1
    assert _count("action_history", "recommendation_id = ?", (recommendation["id"],)) == 1
    assert _inventory(client, ambulance["id"])["simulation_reserved_quantity"] == 2


def _run_in_threads(callables):
    barrier = threading.Barrier(len(callables))
    outcomes = [None] * len(callables)

    def worker(index, call):
        barrier.wait()
        try:
            outcomes[index] = ("ok", call())
        except Exception as exc:  # noqa: BLE001 - the test inspects the type
            outcomes[index] = ("error", exc)

    threads = [threading.Thread(target=worker, args=(i, c)) for i, c in enumerate(callables)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return outcomes


def test_concurrent_approvals_of_the_same_recommendation_reserve_once(client):
    ambulance = _resource(client, "ambulance", "Ambulance Pool", 3)
    incident_id = _incident(client, "same")
    recommendation = _recommendation(client, incident_id)

    def approve():
        return recommendation_repository.record_decision(
            recommendation["id"], incident_id, OperatorDecision.APPROVED, "race"
        )

    outcomes = _run_in_threads([approve, approve, approve])

    successes = [o for o in outcomes if o[0] == "ok"]
    failures = [o[1] for o in outcomes if o[0] == "error"]
    assert len(successes) == 1
    assert len(failures) == 2
    assert all(isinstance(f, recommendation_repository.RecommendationNotPending) for f in failures)
    assert _count("recommendation_reservations") == 1
    assert _count("action_history", "recommendation_id = ?", (recommendation["id"],)) == 1
    assert _inventory(client, ambulance["id"])["simulation_reserved_quantity"] == 2


def test_concurrent_approvals_of_different_recommendations_never_overbook(client):
    ambulance = _resource(client, "ambulance", "Ambulance Pool", 3)
    first_incident, second_incident = _incident(client, "X"), _incident(client, "Y")
    first = _recommendation(client, first_incident)
    second = _recommendation(client, second_incident)  # both think 3 are free

    outcomes = _run_in_threads(
        [
            lambda: recommendation_repository.record_decision(
                first["id"], first_incident, OperatorDecision.APPROVED, None
            ),
            lambda: recommendation_repository.record_decision(
                second["id"], second_incident, OperatorDecision.APPROVED, None
            ),
        ]
    )

    assert sorted(o[0] for o in outcomes) == ["error", "ok"]
    error = next(o[1] for o in outcomes if o[0] == "error")
    assert isinstance(error, reservations.InsufficientStockError)
    inventory = _inventory(client, ambulance["id"])
    assert inventory["simulation_reserved_quantity"] == 2
    assert inventory["simulation_reserved_quantity"] <= inventory["quantity_available"]
    assert _count("recommendation_reservations") == 1
    assert _count("action_history") == 1


def test_database_forbids_two_active_reservations_for_the_same_pair(client):
    _resource(client, "ambulance", "Ambulance Pool", 3)
    recommendation = _recommendation(client, _incident(client, "unique"))
    assert _decide(client, recommendation["id"]).status_code == 200
    resource_id = _sql("SELECT resource_id FROM recommendation_reservations")[0][0]

    with pytest.raises(sqlite3.IntegrityError):
        _sql(
            "INSERT INTO recommendation_reservations "
            "(recommendation_id, resource_id, quantity, status, created_at) "
            "VALUES (?, ?, 1, 'active', '2026-01-01T00:00:00+00:00')",
            (recommendation["id"], resource_id),
        )


# ------------------------------------------------------------------ release paths


def test_plan_completion_releases_the_reservation_and_rejection_releases_it_too(client):
    ambulance = _resource(client, "ambulance", "Ambulance Pool", 3)
    incident_id = _incident(client, "plan")
    recommendation = _recommendation(client, incident_id)
    assert _decide(client, recommendation["id"]).status_code == 200
    plan = client.post(
        f"/api/incidents/{incident_id}/response-plans",
        json={"recommendation_id": recommendation["id"]},
    ).json()
    # Approving the plan does not reserve a second time.
    approved = client.post(f"/api/response-plans/{plan['id']}/decision", json={"decision": "approve"})
    assert approved.status_code == 200, approved.text
    assert _inventory(client, ambulance["id"])["simulation_reserved_quantity"] == 2

    done = client.post(f"/api/response-plans/{plan['id']}/complete", json={})
    assert done.status_code == 200, done.text
    assert _inventory(client, ambulance["id"])["simulation_reserved_quantity"] == 0
    assert _sql("SELECT status, release_reason FROM recommendation_reservations") == [
        ("released", "plan_completed")
    ]


def test_resolving_an_incident_releases_stock_held_by_an_unused_approval(client):
    ambulance = _resource(client, "ambulance", "Ambulance Pool", 3)
    incident_id = _incident(client, "resolve")
    recommendation = _recommendation(client, incident_id)
    assert _decide(client, recommendation["id"]).status_code == 200
    assert _inventory(client, ambulance["id"])["simulation_reserved_quantity"] == 2

    resolved = client.patch(f"/api/incidents/{incident_id}/status", json={"status": "resolved"})

    assert resolved.status_code == 200, resolved.text
    assert _inventory(client, ambulance["id"])["simulation_reserved_quantity"] == 0
    assert _sql("SELECT release_reason FROM recommendation_reservations") == [("incident_resolved",)]


# --------------------------------------------------------------------- migration


def test_migration_16_preserves_data_and_backfills_simulated_holds(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy.db"
    monkeypatch.setattr(config, "DATABASE_PATH", legacy)
    all_migrations = list(migrations.MIGRATIONS)
    monkeypatch.setattr(migrations, "MIGRATIONS", all_migrations[:15])

    connection = sqlite3.connect(legacy, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    assert migrations.run_migrations(connection)[-1] == 15

    now = "2026-11-01T10:00:00+00:00"
    connection.execute(
        "INSERT INTO incidents (hazard_type, description, location, reported_at, "
        "people_affected, help_needed, status, created_at) "
        "VALUES ('flood', 'Legacy flood report with enough detail.', 'Legacy Town', ?, 40, "
        "'[\"medical\"]', 'open', ?)",
        (now, now),
    )
    connection.execute(
        "INSERT INTO resources (resource_type, name, quantity_available, location, "
        "availability_status, created_at) VALUES ('ambulance', 'Legacy Ambulances', 5, 'Depot', "
        "'available', ?)",
        (now,),
    )
    for status in ("approved", "approved"):
        connection.execute(
            "INSERT INTO recommendations (incident_id, status, items, unavailable_needs, "
            "insufficient_needs, summary, created_at) VALUES (1, ?, '[]', '[]', '[]', 'legacy', ?)",
            (status, now),
        )
    # Recommendation 1 has a simulated plan holding 2 units; recommendation 2 a completed one.
    for rec_id, plan_status, qty in ((1, "simulated", 2), (2, "completed", 3)):
        connection.execute(
            "INSERT INTO response_plans (incident_id, recommendation_id, status, summary, created_at) "
            "VALUES (1, ?, ?, 'legacy plan', ?)",
            (rec_id, plan_status, now),
        )
        connection.execute(
            "INSERT INTO response_plan_items (response_plan_id, resource_id, resource_name, "
            "resource_type, resource_location, assigned_quantity) "
            "VALUES (?, 1, 'Legacy Ambulances', 'ambulance', 'Depot', ?)",
            (rec_id, qty),
        )
    before = {
        table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("incidents", "resources", "recommendations", "response_plans", "response_plan_items")
    }

    monkeypatch.setattr(migrations, "MIGRATIONS", all_migrations)
    assert migrations.run_migrations(connection) == [16]

    after = {
        table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in before
    }
    assert after == before  # nothing deleted or added to existing tables
    rows = connection.execute(
        "SELECT recommendation_id, resource_id, quantity, status FROM recommendation_reservations"
    ).fetchall()
    assert [tuple(r) for r in rows] == [(1, 1, 2, "active")]  # only the simulated hold
    assert connection.execute("SELECT quantity_available FROM resources").fetchone()[0] == 5
    assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    assert migrations.run_migrations(connection) == []  # idempotent
    connection.close()
