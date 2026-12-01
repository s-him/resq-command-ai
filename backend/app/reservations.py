"""
Simulated inventory reservations tied to approved recommendations.

PROTOTYPE ONLY. A reservation is a row in `recommendation_reservations`. It marks
registered stock as "held" for an approved recommendation so that two
recommendations cannot claim the same units. It never changes the physical
`resources.quantity_available` value and it never contacts, alerts or dispatches
a real team, vehicle or supply.

Every function here takes an open connection that already holds a
`BEGIN IMMEDIATE` write transaction. The caller decides when to commit or roll
back, which keeps "check availability" and "write reservation" in one atomic step.
"""

import sqlite3
from typing import Any

# SQL fragment: units reserved for the resource aliased as `r` (active rows only).
RESERVED_SQL = """COALESCE((
                       SELECT SUM(rr.quantity)
                       FROM recommendation_reservations rr
                       WHERE rr.resource_id = r.id AND rr.status = 'active'
                   ), 0)"""

RELEASE_REASONS = (
    "plan_rejected",
    "plan_completed",
    "plan_recalled",
    "incident_resolved",
)


class InsufficientStockError(RuntimeError):
    """Raised when at least one recommended line can no longer be reserved.

    `conflicts` lists every affected resource (not just the first) so the
    operator sees the whole picture.
    """

    def __init__(self, recommendation_id: int, conflicts: list[dict[str, Any]]) -> None:
        self.recommendation_id = recommendation_id
        self.conflicts = conflicts
        names = "; ".join(
            f"{item['resource_name']} currently has {item['available_quantity']} unit(s) available, "
            f"but this recommendation requires {item['requested_quantity']}"
            for item in conflicts
        )
        super().__init__(
            f"Recommendation {recommendation_id} cannot be approved because stock changed: {names}."
        )


def reserved_quantity(connection: sqlite3.Connection, resource_id: int) -> int:
    """Units of one resource currently held by active reservations."""
    row = connection.execute(
        """
        SELECT COALESCE(SUM(quantity), 0)
        FROM recommendation_reservations
        WHERE resource_id = ? AND status = 'active'
        """,
        (resource_id,),
    ).fetchone()
    return int(row[0])


def requested_lines(connection: sqlite3.Connection, recommendation_id: int) -> list[sqlite3.Row]:
    """Total recommended units per resource (one row per resource)."""
    return connection.execute(
        """
        SELECT resource_id, SUM(recommended_quantity) AS quantity
        FROM recommendation_items
        WHERE recommendation_id = ?
        GROUP BY resource_id
        ORDER BY MIN(id)
        """,
        (recommendation_id,),
    ).fetchall()


def has_active_reservations(connection: sqlite3.Connection, recommendation_id: int) -> bool:
    row = connection.execute(
        "SELECT 1 FROM recommendation_reservations "
        "WHERE recommendation_id = ? AND status = 'active' LIMIT 1",
        (recommendation_id,),
    ).fetchone()
    return row is not None


def reserve_for_recommendation(
    connection: sqlite3.Connection,
    recommendation_id: int,
    reserved_at: str,
) -> list[dict[str, Any]]:
    """Check current stock for every line, then reserve all lines or none.

    Raises InsufficientStockError before writing anything if any line is short.
    Returns the lines that were reserved.
    """
    lines = requested_lines(connection, recommendation_id)
    conflicts: list[dict[str, Any]] = []
    checked: list[tuple[int, int]] = []
    for line in lines:
        resource = connection.execute(
            "SELECT id, name, quantity_available, availability_status "
            "FROM resources WHERE id = ?",
            (line["resource_id"],),
        ).fetchone()
        requested = int(line["quantity"])
        if resource is None:
            conflicts.append(
                {
                    "resource_id": int(line["resource_id"]),
                    "resource_name": f"Resource #{line['resource_id']}",
                    "requested_quantity": requested,
                    "available_quantity": 0,
                    "availability_status": "missing",
                }
            )
            continue
        if resource["availability_status"] == "available":
            available = max(
                0, int(resource["quantity_available"]) - reserved_quantity(connection, resource["id"])
            )
        else:
            available = 0
        if requested > available:
            conflicts.append(
                {
                    "resource_id": int(resource["id"]),
                    "resource_name": resource["name"],
                    "requested_quantity": requested,
                    "available_quantity": available,
                    "availability_status": resource["availability_status"],
                }
            )
        else:
            checked.append((int(resource["id"]), requested))

    if conflicts:
        raise InsufficientStockError(recommendation_id, conflicts)

    for resource_id, quantity in checked:
        connection.execute(
            """
            INSERT INTO recommendation_reservations
                (recommendation_id, resource_id, quantity, status, created_at)
            VALUES (?, ?, ?, 'active', ?)
            """,
            (recommendation_id, resource_id, quantity, reserved_at),
        )
    return [{"resource_id": rid, "quantity": qty} for rid, qty in checked]


def release_for_recommendation(
    connection: sqlite3.Connection,
    recommendation_id: int,
    reason: str,
    released_at: str,
) -> int:
    """Release a recommendation's active reservations. Returns rows released."""
    if reason not in RELEASE_REASONS:
        raise ValueError(f"Unknown release reason: {reason}")
    cursor = connection.execute(
        """
        UPDATE recommendation_reservations
        SET status = 'released', released_at = ?, release_reason = ?
        WHERE recommendation_id = ? AND status = 'active'
        """,
        (released_at, reason, recommendation_id),
    )
    return cursor.rowcount


def list_reservations(connection: sqlite3.Connection, recommendation_id: int) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT rr.id, rr.recommendation_id, rr.resource_id, r.name AS resource_name,
               rr.quantity, rr.status, rr.created_at, rr.released_at, rr.release_reason
        FROM recommendation_reservations rr
        JOIN resources r ON r.id = rr.resource_id
        WHERE rr.recommendation_id = ?
        ORDER BY rr.id
        """,
        (recommendation_id,),
    ).fetchall()
    return [dict(row) for row in rows]
