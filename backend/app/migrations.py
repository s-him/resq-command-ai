"""
Versioned SQLite schema migrations.

Why this module exists:
- SQLite's `ALTER TABLE ... ADD COLUMN` can add new columns, but it cannot add
  `CHECK` or `FOREIGN KEY` constraints to tables that were created before those
  constraints existed.
- To upgrade older databases safely, we track applied migrations in a
  `schema_migrations` table, check existing rows BEFORE rebuilding any table,
  and perform table rebuilds inside a single SQLite transaction.

Safety rules:
- Existing valid rows and their IDs are always preserved.
- Invalid legacy rows are NEVER silently deleted or modified; migration stops
  with a clear DatabaseMigrationError explaining which table and row IDs need
  to be fixed first.
- Running migrations repeatedly is safe (already-applied versions are skipped).
"""

import json
import sqlite3
from datetime import datetime, timezone


class DatabaseMigrationError(RuntimeError):
    """Raised when an existing database cannot be safely migrated."""


CREATE_SCHEMA_MIGRATIONS_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version     INTEGER PRIMARY KEY,
    name        TEXT    NOT NULL,
    applied_at  TEXT    NOT NULL
)
"""

# Target table definitions (used both for fresh databases and for rebuilding legacy tables).
TARGET_TABLE_SQL: dict[str, str] = {
    "incidents": """
        CREATE TABLE {table_name} (
            id                      INTEGER PRIMARY KEY AUTOINCREMENT,
            hazard_type             TEXT    NOT NULL,
            description             TEXT    NOT NULL,
            location                TEXT    NOT NULL,
            reported_at             TEXT    NOT NULL,
            people_affected         INTEGER NOT NULL CHECK (people_affected >= 0),
            help_needed             TEXT    NOT NULL,
            status                  TEXT    NOT NULL DEFAULT 'open'
                                            CHECK (status IN ('open', 'resolved', 'closed')),
            created_at              TEXT    NOT NULL,
            severity_score          INTEGER,
            severity_level          TEXT,
            severity_explanation    TEXT,
            severity_factors        TEXT,
            severity_rules_version  TEXT,
            latitude                REAL    CHECK (latitude IS NULL OR (latitude >= -90 AND latitude <= 90)),
            longitude               REAL    CHECK (longitude IS NULL OR (longitude >= -180 AND longitude <= 180)),
            CHECK ((latitude IS NULL AND longitude IS NULL)
                   OR (latitude IS NOT NULL AND longitude IS NOT NULL))
        )
    """,
    "resources": """
        CREATE TABLE {table_name} (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            resource_type       TEXT    NOT NULL,
            name                TEXT    NOT NULL,
            quantity_available  INTEGER NOT NULL CHECK (quantity_available >= 0),
            location            TEXT    NOT NULL,
            availability_status TEXT    NOT NULL
                                        CHECK (availability_status IN ('available', 'limited', 'unavailable')),
            created_at          TEXT    NOT NULL
        )
    """,
    "recommendations": """
        CREATE TABLE {table_name} (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_id         INTEGER NOT NULL,
            status              TEXT    NOT NULL DEFAULT 'pending'
                                        CHECK (status IN ('pending', 'approved', 'rejected')),
            items               TEXT    NOT NULL,
            unavailable_needs   TEXT    NOT NULL,
            insufficient_needs  TEXT,
            summary             TEXT    NOT NULL,
            created_at          TEXT    NOT NULL,
            decision_note       TEXT,
            decided_at          TEXT,
            FOREIGN KEY (incident_id) REFERENCES incidents (id)
        )
    """,
    "action_history": """
        CREATE TABLE {table_name} (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_id        INTEGER NOT NULL,
            recommendation_id  INTEGER NOT NULL,
            action             TEXT    NOT NULL,
            decision           TEXT    NOT NULL CHECK (decision IN ('approved', 'rejected')),
            note               TEXT,
            created_at         TEXT    NOT NULL,
            FOREIGN KEY (incident_id) REFERENCES incidents (id),
            FOREIGN KEY (recommendation_id) REFERENCES recommendations (id)
        )
    """,
    "recommendation_items": """
        CREATE TABLE {table_name} (
            id                   INTEGER PRIMARY KEY AUTOINCREMENT,
            recommendation_id    INTEGER NOT NULL,
            resource_id          INTEGER NOT NULL,
            recommended_quantity INTEGER NOT NULL CHECK (recommended_quantity > 0),
            available_quantity   INTEGER NOT NULL CHECK (available_quantity >= 0),
            for_help_needed      TEXT    NOT NULL,
            explanation          TEXT    NOT NULL,
            FOREIGN KEY (recommendation_id) REFERENCES recommendations (id),
            FOREIGN KEY (resource_id) REFERENCES resources (id),
            UNIQUE (recommendation_id, resource_id)
        )
    """,
}

# Ordered list of columns for each target table (used during table rebuilds).
TARGET_TABLE_COLUMNS: dict[str, list[str]] = {
    "incidents": [
        "id",
        "hazard_type",
        "description",
        "location",
        "reported_at",
        "people_affected",
        "help_needed",
        "status",
        "created_at",
        "severity_score",
        "severity_level",
        "severity_explanation",
        "severity_factors",
        "severity_rules_version",
        "latitude",
        "longitude",
    ],
    "resources": [
        "id",
        "resource_type",
        "name",
        "quantity_available",
        "location",
        "availability_status",
        "created_at",
    ],
    "recommendations": [
        "id",
        "incident_id",
        "status",
        "items",
        "unavailable_needs",
        "insufficient_needs",
        "summary",
        "created_at",
        "decision_note",
        "decided_at",
    ],
    "action_history": [
        "id",
        "incident_id",
        "recommendation_id",
        "action",
        "decision",
        "note",
        "created_at",
    ],
}

# Expected constraint snippets in sqlite_master to detect legacy tables lacking CHECKs.
REQUIRED_SCHEMA_SNIPPETS: dict[str, list[str]] = {
    "incidents": ["people_affected >= 0", "status IN ('open', 'resolved', 'closed')", "latitude >= -90"],
    "resources": ["quantity_available >= 0", "availability_status IN ('available', 'limited', 'unavailable')"],
    "recommendations": ["status IN ('pending', 'approved', 'rejected')", "FOREIGN KEY (incident_id)"],
    "action_history": ["decision IN ('approved', 'rejected')", "FOREIGN KEY (recommendation_id)"],
}

CREATE_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_incidents_status ON incidents (status)",
    "CREATE INDEX IF NOT EXISTS idx_recommendations_incident_id ON recommendations (incident_id)",
    "CREATE INDEX IF NOT EXISTS idx_action_history_incident_id ON action_history (incident_id)",
    "CREATE INDEX IF NOT EXISTS idx_action_history_recommendation_id ON action_history (recommendation_id)",
]

CREATE_RECOMMENDATION_ITEM_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_recommendation_items_recommendation_id "
    "ON recommendation_items (recommendation_id)",
    "CREATE INDEX IF NOT EXISTS idx_recommendation_items_resource_id "
    "ON recommendation_items (resource_id)",
]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _existing_tables(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {row["name"] for row in rows}


def _table_columns(connection: sqlite3.Connection, table_name: str) -> set[str]:
    if table_name not in TARGET_TABLE_SQL:
        raise ValueError(f"Unsupported table: {table_name}")
    rows = connection.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {row["name"] for row in rows}


def _table_ddl(connection: sqlite3.Connection, table_name: str) -> str:
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row["sql"] if row and row["sql"] else ""


def _table_needs_rebuild(connection: sqlite3.Connection, table_name: str) -> bool:
    """Return True if an existing table is missing required columns or constraints."""
    existing_cols = _table_columns(connection, table_name)
    required_cols = set(TARGET_TABLE_COLUMNS[table_name])
    if not required_cols.issubset(existing_cols):
        return True

    ddl = _table_ddl(connection, table_name)
    for snippet in REQUIRED_SCHEMA_SNIPPETS[table_name]:
        if snippet not in ddl:
            return True

    return False


def _validate_legacy_data(connection: sqlite3.Connection) -> list[str]:
    """Check existing rows against the intended constraints BEFORE rebuilding tables.

    Returns a list of human-readable error strings (empty if all rows are valid).
    Never modifies or deletes any rows.
    """
    issues: list[str] = []
    tables = _existing_tables(connection)

    if "incidents" in tables:
        cols = _table_columns(connection, "incidents")
        bad_people = [
            row["id"]
            for row in connection.execute(
                "SELECT id FROM incidents WHERE people_affected IS NULL OR people_affected < 0"
            ).fetchall()
        ]
        if bad_people:
            issues.append(
                f"Table 'incidents': rows {bad_people} have negative or NULL people_affected."
            )

        bad_status = [
            row["id"]
            for row in connection.execute(
                "SELECT id FROM incidents WHERE status NOT IN ('open', 'resolved', 'closed')"
            ).fetchall()
        ]
        if bad_status:
            issues.append(
                f"Table 'incidents': rows {bad_status} have invalid status "
                "(expected 'open', 'resolved', or 'closed')."
            )

        if "latitude" in cols and "longitude" in cols:
            bad_coords = [
                row["id"]
                for row in connection.execute(
                    """
                    SELECT id FROM incidents
                    WHERE (latitude IS NULL) != (longitude IS NULL)
                       OR (latitude IS NOT NULL AND (latitude < -90 OR latitude > 90))
                       OR (longitude IS NOT NULL AND (longitude < -180 OR longitude > 180))
                    """
                ).fetchall()
            ]
            if bad_coords:
                issues.append(
                    f"Table 'incidents': rows {bad_coords} have invalid or unpaired "
                    "latitude/longitude coordinates."
                )

    if "resources" in tables:
        bad_qty = [
            row["id"]
            for row in connection.execute(
                "SELECT id FROM resources WHERE quantity_available IS NULL OR quantity_available < 0"
            ).fetchall()
        ]
        if bad_qty:
            issues.append(
                f"Table 'resources': rows {bad_qty} have negative or NULL quantity_available."
            )

        bad_avail = [
            row["id"]
            for row in connection.execute(
                """
                SELECT id FROM resources
                WHERE availability_status NOT IN ('available', 'limited', 'unavailable')
                """
            ).fetchall()
        ]
        if bad_avail:
            issues.append(
                f"Table 'resources': rows {bad_avail} have invalid availability_status "
                "(expected 'available', 'limited', or 'unavailable')."
            )

    if "recommendations" in tables:
        bad_rec_status = [
            row["id"]
            for row in connection.execute(
                """
                SELECT id FROM recommendations
                WHERE status NOT IN ('pending', 'approved', 'rejected')
                """
            ).fetchall()
        ]
        if bad_rec_status:
            issues.append(
                f"Table 'recommendations': rows {bad_rec_status} have invalid status "
                "(expected 'pending', 'approved', or 'rejected')."
            )

        if "incidents" in tables:
            orphan_recs = [
                row["id"]
                for row in connection.execute(
                    """
                    SELECT r.id FROM recommendations r
                    LEFT JOIN incidents i ON i.id = r.incident_id
                    WHERE i.id IS NULL
                    """
                ).fetchall()
            ]
            if orphan_recs:
                issues.append(
                    f"Table 'recommendations': rows {orphan_recs} reference a missing incident_id."
                )

    if "action_history" in tables:
        bad_decisions = [
            row["id"]
            for row in connection.execute(
                "SELECT id FROM action_history WHERE decision NOT IN ('approved', 'rejected')"
            ).fetchall()
        ]
        if bad_decisions:
            issues.append(
                f"Table 'action_history': rows {bad_decisions} have invalid decision "
                "(expected 'approved' or 'rejected')."
            )

        if "incidents" in tables:
            orphan_hist_inc = [
                row["id"]
                for row in connection.execute(
                    """
                    SELECT h.id FROM action_history h
                    LEFT JOIN incidents i ON i.id = h.incident_id
                    WHERE i.id IS NULL
                    """
                ).fetchall()
            ]
            if orphan_hist_inc:
                issues.append(
                    f"Table 'action_history': rows {orphan_hist_inc} reference a missing incident_id."
                )

        if "recommendations" in tables:
            orphan_hist_rec = [
                row["id"]
                for row in connection.execute(
                    """
                    SELECT h.id FROM action_history h
                    LEFT JOIN recommendations r ON r.id = h.recommendation_id
                    WHERE r.id IS NULL
                    """
                ).fetchall()
            ]
            if orphan_hist_rec:
                issues.append(
                    f"Table 'action_history': rows {orphan_hist_rec} reference a missing recommendation_id."
                )

    return issues


def _rebuild_table(connection: sqlite3.Connection, table_name: str) -> None:
    """Rebuild one existing table with the target schema, preserving all rows and IDs."""
    temp_name = f"{table_name}__migration_new"
    existing_cols = _table_columns(connection, table_name)
    target_cols = TARGET_TABLE_COLUMNS[table_name]

    select_expressions = [
        col if col in existing_cols else f"NULL AS {col}" for col in target_cols
    ]
    cols_csv = ", ".join(target_cols)
    select_csv = ", ".join(select_expressions)

    connection.execute(f"DROP TABLE IF EXISTS {temp_name}")
    connection.execute(TARGET_TABLE_SQL[table_name].format(table_name=temp_name))
    connection.execute(
        f"INSERT INTO {temp_name} ({cols_csv}) SELECT {select_csv} FROM {table_name}"
    )
    connection.execute(f"DROP TABLE {table_name}")
    connection.execute(f"ALTER TABLE {temp_name} RENAME TO {table_name}")


def _migration_001_create_missing_tables(connection: sqlite3.Connection) -> None:
    """Create any missing tables with full constraints and indexes."""
    tables = _existing_tables(connection)
    for table_name in ("incidents", "resources", "recommendations", "action_history"):
        if table_name not in tables:
            connection.execute(TARGET_TABLE_SQL[table_name].format(table_name=table_name))
    for index_sql in CREATE_INDEXES:
        connection.execute(index_sql)


def _migration_002_rebuild_legacy_tables_with_constraints(
    connection: sqlite3.Connection,
) -> None:
    """Upgrade any pre-existing tables lacking CHECK/FK constraints or new columns."""
    tables_to_rebuild = [
        name
        for name in ("incidents", "resources", "recommendations", "action_history")
        if _table_needs_rebuild(connection, name)
    ]

    if tables_to_rebuild:
        issues = _validate_legacy_data(connection)
        if issues:
            details = "\n  - ".join(issues)
            raise DatabaseMigrationError(
                "Database migration halted because existing rows violate the new "
                "schema constraints. No data was modified or deleted.\n"
                "Back up data/relief.db, fix or remove the invalid rows listed below, "
                "and restart the backend:\n"
                f"  - {details}"
            )

        for table_name in tables_to_rebuild:
            _rebuild_table(connection, table_name)

    for index_sql in CREATE_INDEXES:
        connection.execute(index_sql)

    fk_violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if fk_violations:
        raise DatabaseMigrationError(
            f"Database migration halted: foreign key check failed on {len(fk_violations)} row(s). "
            "No changes were committed."
        )


def _migration_003_normalize_recommendation_items(
    connection: sqlite3.Connection,
) -> None:
    """Create recommendation_items and migrate existing JSON matched items safely.

    Legacy JSON in recommendations.items is preserved untouched (never dropped
    or silently altered). If any legacy item references a missing resource or
    has invalid data, migration halts with DatabaseMigrationError and rolls back.
    """
    tables = _existing_tables(connection)
    if "recommendation_items" not in tables:
        connection.execute(
            TARGET_TABLE_SQL["recommendation_items"].format(table_name="recommendation_items")
        )

    for index_sql in CREATE_RECOMMENDATION_ITEM_INDEXES:
        connection.execute(index_sql)

    existing_resource_ids = {
        row["id"] for row in connection.execute("SELECT id FROM resources").fetchall()
    }
    rec_rows = connection.execute("SELECT id, items FROM recommendations ORDER BY id").fetchall()

    issues: list[str] = []
    rows_to_insert: list[tuple] = []

    for rec_row in rec_rows:
        rec_id = rec_row["id"]
        raw_items = rec_row["items"]
        if not raw_items:
            continue

        try:
            parsed_items = json.loads(raw_items)
        except json.JSONDecodeError as exc:
            issues.append(
                f"Recommendation #{rec_id}: invalid JSON in 'items' column ({exc.msg})."
            )
            continue

        if not isinstance(parsed_items, list):
            issues.append(
                f"Recommendation #{rec_id}: 'items' column is not a JSON list."
            )
            continue

        seen_resources: set[int] = set()
        for idx, item in enumerate(parsed_items):
            if not isinstance(item, dict):
                issues.append(
                    f"Recommendation #{rec_id}, item #{idx}: expected an object."
                )
                continue

            resource_id = item.get("resource_id")
            if not isinstance(resource_id, int) or isinstance(resource_id, bool):
                issues.append(
                    f"Recommendation #{rec_id}, item #{idx}: missing or invalid resource_id ({resource_id!r})."
                )
                continue

            if resource_id not in existing_resource_ids:
                issues.append(
                    f"Recommendation #{rec_id}, item #{idx}: resource_id={resource_id} "
                    "does not exist in 'resources'."
                )
                continue

            if resource_id in seen_resources:
                issues.append(
                    f"Recommendation #{rec_id}, item #{idx}: duplicate resource_id={resource_id} "
                    "in the same recommendation."
                )
                continue
            seen_resources.add(resource_id)

            rec_qty = item.get("recommended_quantity")
            if not isinstance(rec_qty, int) or isinstance(rec_qty, bool) or rec_qty <= 0:
                issues.append(
                    f"Recommendation #{rec_id}, item #{idx} (resource_id={resource_id}): "
                    f"recommended_quantity must be a positive integer (got {rec_qty!r})."
                )
                continue

            avail_qty = item.get("available_quantity")
            if not isinstance(avail_qty, int) or isinstance(avail_qty, bool) or avail_qty < 0:
                issues.append(
                    f"Recommendation #{rec_id}, item #{idx} (resource_id={resource_id}): "
                    f"available_quantity must be a non-negative integer (got {avail_qty!r})."
                )
                continue

            for_help = item.get("for_help_needed", [])
            if not isinstance(for_help, list):
                issues.append(
                    f"Recommendation #{rec_id}, item #{idx} (resource_id={resource_id}): "
                    "for_help_needed must be a list."
                )
                continue

            explanation = item.get("explanation", "")
            if not isinstance(explanation, str):
                issues.append(
                    f"Recommendation #{rec_id}, item #{idx} (resource_id={resource_id}): "
                    "explanation must be text."
                )
                continue

            rows_to_insert.append(
                (
                    rec_id,
                    resource_id,
                    rec_qty,
                    avail_qty,
                    json.dumps(for_help),
                    explanation,
                )
            )

    if issues:
        details = "\n  - ".join(issues)
        raise DatabaseMigrationError(
            "Migration 003 (normalize recommendation_items) halted because one or more "
            "legacy recommendation items cannot be safely migrated. No data was modified "
            "or discarded.\n"
            "Back up data/relief.db, fix the invalid legacy items below, and restart:\n"
            f"  - {details}"
        )

    for row_values in rows_to_insert:
        connection.execute(
            """
            INSERT OR IGNORE INTO recommendation_items
                (recommendation_id, resource_id, recommended_quantity,
                 available_quantity, for_help_needed, explanation)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            row_values,
        )

    fk_violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if fk_violations:
        raise DatabaseMigrationError(
            f"Migration 003 halted: foreign key check failed on {len(fk_violations)} row(s). "
            "No changes were committed."
        )



def _migration_004_create_external_alert_tables(connection: sqlite3.Connection) -> None:
    """Create non-destructive tables for imported alerts and provider sync history."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS external_alerts (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            source              TEXT NOT NULL CHECK (source IN ('gdacs', 'usgs')),
            source_event_id     TEXT NOT NULL,
            event_type          TEXT NOT NULL,
            hazard_type         TEXT NOT NULL,
            title               TEXT NOT NULL,
            description         TEXT,
            location            TEXT,
            country             TEXT,
            alert_level         TEXT,
            alert_score         REAL,
            severity_value      REAL,
            severity_unit       TEXT,
            severity_text       TEXT,
            latitude            REAL CHECK (latitude IS NULL OR (latitude >= -90 AND latitude <= 90)),
            longitude           REAL CHECK (longitude IS NULL OR (longitude >= -180 AND longitude <= 180)),
            depth_km            REAL,
            event_at            TEXT,
            source_updated_at   TEXT,
            source_url          TEXT,
            raw_data            TEXT NOT NULL,
            first_seen_at       TEXT NOT NULL,
            last_seen_at        TEXT NOT NULL,
            review_status       TEXT NOT NULL DEFAULT 'new'
                                    CHECK (review_status IN ('new', 'reviewed', 'dismissed')),
            reviewed_at         TEXT,
            review_note         TEXT,
            CHECK ((latitude IS NULL AND longitude IS NULL)
                   OR (latitude IS NOT NULL AND longitude IS NOT NULL)),
            UNIQUE (source, source_event_id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS alert_sync_runs (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            source          TEXT NOT NULL CHECK (source IN ('gdacs', 'usgs')),
            status          TEXT NOT NULL CHECK (status IN ('success', 'failed')),
            fetched_count   INTEGER NOT NULL CHECK (fetched_count >= 0),
            created_count   INTEGER NOT NULL CHECK (created_count >= 0),
            updated_count   INTEGER NOT NULL CHECK (updated_count >= 0),
            error_message   TEXT,
            started_at      TEXT NOT NULL,
            finished_at     TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_external_alerts_event_at ON external_alerts (event_at)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_external_alerts_review_status ON external_alerts (review_status)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_external_alerts_hazard_type ON external_alerts (hazard_type)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_alert_sync_runs_source_id ON alert_sync_runs (source, id)"
    )



def _migration_005_create_alert_assessments(connection: sqlite3.Connection) -> None:
    """Create immutable snapshots from the specialist-agent assessment pipeline."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS alert_assessments (
            id                      INTEGER PRIMARY KEY AUTOINCREMENT,
            external_alert_id       INTEGER NOT NULL,
            source                  TEXT NOT NULL CHECK (source IN ('gdacs', 'usgs')),
            source_event_id         TEXT NOT NULL,
            title                   TEXT NOT NULL,
            hazard_type             TEXT NOT NULL,
            engine_version          TEXT NOT NULL,
            assessment_status       TEXT NOT NULL CHECK (assessment_status = 'completed'),
            review_priority         TEXT NOT NULL CHECK (
                review_priority IN (
                    'urgent_review',
                    'priority_review',
                    'routine_review',
                    'human_interpretation_required'
                )
            ),
            human_review_required   INTEGER NOT NULL CHECK (human_review_required IN (0, 1)),
            summary                 TEXT NOT NULL,
            agents_json             TEXT NOT NULL,
            disclaimer              TEXT NOT NULL,
            generated_at            TEXT NOT NULL,
            FOREIGN KEY (external_alert_id) REFERENCES external_alerts (id) ON DELETE RESTRICT
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_alert_assessments_alert_id "
        "ON alert_assessments (external_alert_id, id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_alert_assessments_priority "
        "ON alert_assessments (review_priority, id)"
    )



def _migration_006_add_resource_coordinates_and_match_distances(
    connection: sqlite3.Connection,
) -> None:
    """Add optional coordinates to resources and distances to saved suggestions."""
    resource_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(resources)").fetchall()
    }
    if "latitude" not in resource_columns:
        connection.execute(
            "ALTER TABLE resources ADD COLUMN latitude REAL "
            "CHECK (latitude IS NULL OR (latitude >= -90 AND latitude <= 90))"
        )
    if "longitude" not in resource_columns:
        connection.execute(
            "ALTER TABLE resources ADD COLUMN longitude REAL "
            "CHECK (longitude IS NULL OR (longitude >= -180 AND longitude <= 180))"
        )

    recommendation_item_columns = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(recommendation_items)").fetchall()
    }
    if "distance_km" not in recommendation_item_columns:
        connection.execute(
            "ALTER TABLE recommendation_items ADD COLUMN distance_km REAL "
            "CHECK (distance_km IS NULL OR distance_km >= 0)"
        )
    if "distance_basis" not in recommendation_item_columns:
        connection.execute(
            "ALTER TABLE recommendation_items ADD COLUMN distance_basis TEXT "
            "NOT NULL DEFAULT 'not_available' "
            "CHECK (distance_basis IN ('haversine_straight_line', 'not_available'))"
        )



def _migration_007_create_response_plan_simulation_tables(
    connection: sqlite3.Connection,
) -> None:
    """Create human-gated response plans, simulation reservations and audit records."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS response_plans (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_id         INTEGER NOT NULL,
            recommendation_id   INTEGER NOT NULL UNIQUE,
            status              TEXT NOT NULL DEFAULT 'pending'
                                    CHECK (status IN ('pending', 'simulated', 'rejected', 'completed')),
            summary             TEXT NOT NULL,
            decision_note       TEXT,
            created_at          TEXT NOT NULL,
            decided_at          TEXT,
            completed_at        TEXT,
            FOREIGN KEY (incident_id) REFERENCES incidents (id),
            FOREIGN KEY (recommendation_id) REFERENCES recommendations (id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS response_plan_items (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            response_plan_id    INTEGER NOT NULL,
            resource_id         INTEGER NOT NULL,
            resource_name       TEXT NOT NULL,
            resource_type       TEXT NOT NULL,
            resource_location   TEXT NOT NULL,
            assigned_quantity   INTEGER NOT NULL CHECK (assigned_quantity > 0),
            distance_km         REAL CHECK (distance_km IS NULL OR distance_km >= 0),
            distance_basis      TEXT NOT NULL DEFAULT 'not_available'
                                    CHECK (distance_basis IN ('haversine_straight_line', 'not_available')),
            FOREIGN KEY (response_plan_id) REFERENCES response_plans (id),
            FOREIGN KEY (resource_id) REFERENCES resources (id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS response_plan_actions (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            response_plan_id    INTEGER NOT NULL,
            action              TEXT NOT NULL
                                    CHECK (action IN ('created', 'simulated', 'rejected', 'completed')),
            note                TEXT,
            created_at          TEXT NOT NULL,
            FOREIGN KEY (response_plan_id) REFERENCES response_plans (id)
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_response_plans_incident_id "
        "ON response_plans (incident_id, id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_response_plans_status "
        "ON response_plans (status, id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_response_plan_items_resource "
        "ON response_plan_items (resource_id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_response_plan_actions_plan "
        "ON response_plan_actions (response_plan_id, id)"
    )



def _migration_008_link_reviewed_alerts_to_incidents(
    connection: sqlite3.Connection,
) -> None:
    """Add an optional one-way link from a reviewed external alert to its incident."""
    columns = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(external_alerts)").fetchall()
    }
    if "linked_incident_id" not in columns:
        connection.execute(
            "ALTER TABLE external_alerts ADD COLUMN linked_incident_id "
            "INTEGER REFERENCES incidents (id)"
        )
    if "linked_at" not in columns:
        connection.execute(
            "ALTER TABLE external_alerts ADD COLUMN linked_at TEXT"
        )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_external_alerts_linked_incident "
        "ON external_alerts (linked_incident_id)"
    )



def _migration_009_create_resource_change_history(
    connection: sqlite3.Connection,
) -> None:
    """Create an audit trail for resource registration and inventory edits."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS resource_change_history (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            resource_id     INTEGER NOT NULL,
            action          TEXT NOT NULL CHECK (action IN ('created', 'updated')),
            changes_json    TEXT NOT NULL,
            note            TEXT,
            created_at      TEXT NOT NULL,
            FOREIGN KEY (resource_id) REFERENCES resources (id) ON DELETE RESTRICT
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_resource_change_history_resource "
        "ON resource_change_history (resource_id, id)"
    )



def _migration_010_create_incident_updates(
    connection: sqlite3.Connection,
) -> None:
    """Create immutable incident status and operator-note timeline events."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS incident_updates (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_id     INTEGER NOT NULL,
            event_type      TEXT NOT NULL
                                CHECK (event_type IN ('status_changed', 'operator_note')),
            previous_status TEXT
                                CHECK (previous_status IS NULL OR previous_status IN ('open', 'resolved', 'closed')),
            new_status      TEXT
                                CHECK (new_status IS NULL OR new_status IN ('open', 'resolved', 'closed')),
            note            TEXT,
            created_at      TEXT NOT NULL,
            FOREIGN KEY (incident_id) REFERENCES incidents (id) ON DELETE RESTRICT,
            CHECK (
                (event_type = 'status_changed'
                    AND previous_status IS NOT NULL
                    AND new_status IS NOT NULL
                    AND previous_status != new_status)
                OR
                (event_type = 'operator_note'
                    AND previous_status IS NULL
                    AND new_status IS NULL
                    AND note IS NOT NULL)
            )
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_incident_updates_incident "
        "ON incident_updates (incident_id, id)"
    )


def _migration_011_create_incident_agent_runs(connection: sqlite3.Connection) -> None:
    """Store immutable inputs, outputs, modes and timings for incident-agent runs."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS incident_agent_runs (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_id     INTEGER NOT NULL,
            inputs_summary  TEXT NOT NULL,
            agents_json     TEXT NOT NULL,
            summary         TEXT NOT NULL,
            engine_version  TEXT NOT NULL,
            duration_ms     INTEGER NOT NULL CHECK (duration_ms >= 0),
            generated_at    TEXT NOT NULL,
            FOREIGN KEY (incident_id) REFERENCES incidents (id) ON DELETE RESTRICT
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_incident_agent_runs_incident "
        "ON incident_agent_runs (incident_id, id)"
    )


def _migration_012_add_incident_event_and_hazard_signal_fields(connection: sqlite3.Connection) -> None:
    """Add optional event time and provider/magnitude inputs used by severity rules v2."""
    columns = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(incidents)").fetchall()
    }
    if "event_at" not in columns:
        connection.execute("ALTER TABLE incidents ADD COLUMN event_at TEXT")
    if "hazard_magnitude" not in columns:
        connection.execute(
            "ALTER TABLE incidents ADD COLUMN hazard_magnitude REAL "
            "CHECK (hazard_magnitude IS NULL OR hazard_magnitude >= 0)"
        )
    if "hazard_magnitude_unit" not in columns:
        connection.execute(
            "ALTER TABLE incidents ADD COLUMN hazard_magnitude_unit TEXT"
        )
    if "provider_alert_level" not in columns:
        connection.execute(
            "ALTER TABLE incidents ADD COLUMN provider_alert_level TEXT "
            "CHECK (provider_alert_level IS NULL OR provider_alert_level IN ('red', 'orange', 'green'))"
        )


def _migration_013_add_dispatch_mode_and_deployment_ledger(
    connection: sqlite3.Connection,
) -> None:
    """Add persistent MANUAL/AUTO settings and explicit simulated deployment records."""
    response_plan_columns = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(response_plans)").fetchall()
    }
    if "dispatch_mode" not in response_plan_columns:
        connection.execute(
            "ALTER TABLE response_plans ADD COLUMN dispatch_mode TEXT NOT NULL "
            "DEFAULT 'manual' CHECK (dispatch_mode IN ('manual', 'auto'))"
        )

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS dispatch_settings (
            id              INTEGER PRIMARY KEY CHECK (id = 1),
            mode            TEXT NOT NULL DEFAULT 'manual'
                                CHECK (mode IN ('manual', 'auto')),
            paused          INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1)),
            minimum_severity TEXT NOT NULL DEFAULT 'High'
                                CHECK (minimum_severity IN ('High', 'Critical')),
            updated_at      TEXT NOT NULL,
            updated_by      TEXT NOT NULL DEFAULT 'operator'
        )
        """
    )
    connection.execute(
        """
        INSERT OR IGNORE INTO dispatch_settings
            (id, mode, paused, minimum_severity, updated_at, updated_by)
        VALUES (1, 'manual', 0, 'High', ?, 'system-migration')
        """,
        (_utc_now_iso(),),
    )

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS dispatch_deployments (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id             INTEGER NOT NULL,
            incident_id         INTEGER NOT NULL,
            resource_id         INTEGER NOT NULL,
            assigned_quantity   INTEGER NOT NULL CHECK (assigned_quantity > 0),
            status              TEXT NOT NULL DEFAULT 'deployed'
                                    CHECK (status IN ('deployed', 'recalled', 'completed')),
            actor               TEXT NOT NULL,
            created_at          TEXT NOT NULL,
            updated_at          TEXT,
            FOREIGN KEY (plan_id) REFERENCES response_plans (id) ON DELETE RESTRICT,
            FOREIGN KEY (incident_id) REFERENCES incidents (id) ON DELETE RESTRICT,
            FOREIGN KEY (resource_id) REFERENCES resources (id) ON DELETE RESTRICT,
            UNIQUE (plan_id, resource_id)
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_dispatch_deployments_resource_status
        ON dispatch_deployments (resource_id, status)
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_dispatch_deployments_incident_status
        ON dispatch_deployments (incident_id, status)
        """
    )

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS dispatch_audit_events (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_id         INTEGER NOT NULL,
            recommendation_id   INTEGER,
            plan_id              INTEGER,
            action               TEXT NOT NULL,
            actor                TEXT NOT NULL,
            note                 TEXT,
            created_at           TEXT NOT NULL,
            FOREIGN KEY (incident_id) REFERENCES incidents (id) ON DELETE RESTRICT,
            FOREIGN KEY (recommendation_id) REFERENCES recommendations (id) ON DELETE RESTRICT,
            FOREIGN KEY (plan_id) REFERENCES response_plans (id) ON DELETE RESTRICT
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_dispatch_audit_incident
        ON dispatch_audit_events (incident_id, id)
        """
    )


def _migration_014_create_action_log(connection: sqlite3.Connection) -> None:
    """Add one append-only alert/action log, filled by triggers so no write skips it."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS action_log (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_id         INTEGER,
            resource_id         INTEGER,
            recommendation_id   INTEGER,
            alert_type          TEXT NOT NULL,
            message             TEXT NOT NULL,
            operator_decision   TEXT,
            note                TEXT,
            actor               TEXT NOT NULL,
            created_at          TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_action_log_incident ON action_log (incident_id, id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_action_log_created ON action_log (created_at, id)"
    )

    columns = (
        "incident_id, resource_id, recommendation_id, alert_type, message, "
        "operator_decision, note, actor, created_at"
    )
    # (source table, SELECT list using {r} for the source row, extra FROM/WHERE)
    sources = [
        ("incidents", """{r}.id, NULL, NULL, 'incident_reported',
            'Incident #' || {r}.id || ' reported: ' || replace({r}.hazard_type, '_', ' ')
              || ' at ' || {r}.location
              || COALESCE(' (severity at intake: ' || {r}.severity_level || ', '
              || {r}.severity_score || '/100)', ''),
            NULL, NULL, 'system', {r}.created_at""", "", "1"),
        ("recommendations", """{r}.incident_id, NULL, {r}.id, 'recommendation_generated',
            {r}.summary, NULL, NULL, 'system', {r}.created_at""", "", "1"),
        ("action_history", """{r}.incident_id, NULL, {r}.recommendation_id,
            'recommendation_' || {r}.decision,
            CASE WHEN {r}.note LIKE 'system-auto:%'
              THEN 'Recommendation #' || {r}.recommendation_id
                || ' approved automatically by the AUTO simulation policy (no human review).'
              ELSE 'Operator ' || {r}.decision || ' recommendation #' || {r}.recommendation_id
                || '. Approval alone reserves no stock.' END,
            {r}.decision, {r}.note,
            CASE WHEN {r}.note LIKE 'system-auto:%' THEN 'system-auto' ELSE 'operator' END,
            {r}.created_at""", "", "1"),
        ("incident_updates", """{r}.incident_id, NULL, NULL,
            CASE {r}.event_type WHEN 'status_changed' THEN 'incident_status_changed'
              ELSE 'incident_operator_note' END,
            CASE {r}.event_type WHEN 'status_changed'
              THEN 'Incident #' || {r}.incident_id || ' status changed from '
                || {r}.previous_status || ' to ' || {r}.new_status || '.'
              ELSE 'Operator note added to incident #' || {r}.incident_id || '.' END,
            NULL, {r}.note, 'operator', {r}.created_at""", "", "1"),
        # A recall is stored as a 'completed' plan action too; it is logged once,
        # from the dispatch audit table.
        ("response_plan_actions", """p.incident_id, NULL, p.recommendation_id,
            'response_plan_' || {r}.action,
            'Response plan #' || p.id || ' ' || CASE {r}.action
              WHEN 'simulated' THEN 'approved for simulation; stock reserved virtually.'
              ELSE {r}.action || '.' END,
            CASE WHEN p.dispatch_mode = 'manual' AND {r}.action IN ('simulated', 'rejected')
              THEN CASE {r}.action WHEN 'simulated' THEN 'approved' ELSE 'rejected' END END,
            {r}.note,
            CASE WHEN p.dispatch_mode = 'auto' AND {r}.action IN ('created', 'simulated')
              THEN 'system-auto' ELSE 'operator' END,
            {r}.created_at""", "response_plans p",
            """p.id = {r}.response_plan_id AND NOT ({r}.action = 'completed' AND EXISTS (
              SELECT 1 FROM dispatch_audit_events e
              WHERE e.plan_id = p.id AND e.action = 'recalled')
              OR {r}.action = 'completed' AND EXISTS (
              SELECT 1 FROM dispatch_deployments d
              WHERE d.plan_id = p.id AND d.status = 'recalled'))"""),
        ("dispatch_audit_events", """{r}.incident_id, NULL, {r}.recommendation_id,
            'dispatch_' || {r}.action,
            'Simulated dispatch for incident #' || {r}.incident_id || ': '
              || replace({r}.action, '_', ' ') || '.',
            NULL, {r}.note, {r}.actor, {r}.created_at""", "",
            "{r}.action != 'completed'"),
        ("resource_change_history", """NULL, {r}.resource_id, NULL, 'resource_' || {r}.action,
            'Resource #' || {r}.resource_id || ' ' || {r}.action || '.',
            NULL, {r}.note, 'operator', {r}.created_at""", "", "1"),
    ]

    # Copy existing history first, oldest first, so upgraded databases keep it.
    selects = []
    for table, fields, join, condition in sources:
        from_clause = f"{table} AS s" + (f", {join}" if join else "")
        selects.append(
            f"SELECT {fields.format(r='s')} FROM {from_clause} WHERE {condition.format(r='s')}"
        )
    names = [name.strip() for name in columns.split(",")]
    connection.execute(f"CREATE TEMP TABLE action_log_backfill ({columns})")
    for select in selects:
        connection.execute(f"INSERT INTO action_log_backfill {select}")
    connection.execute(
        f"INSERT INTO action_log ({columns}) "
        f"SELECT {', '.join(names)} FROM action_log_backfill ORDER BY created_at"
    )
    connection.execute("DROP TABLE action_log_backfill")

    for table, fields, join, condition in sources:
        from_clause = f" FROM {join}" if join else ""
        connection.execute(
            f"CREATE TRIGGER IF NOT EXISTS trg_action_log_{table} "
            f"AFTER INSERT ON {table} BEGIN "
            f"INSERT INTO action_log ({columns}) "
            f"SELECT {fields.format(r='NEW')}{from_clause} "
            f"WHERE {condition.format(r='NEW')}; END"
        )

    # External-alert reviews are updates. Only the latest review of each alert is
    # stored, so that is all an upgrade can copy.
    review_fields = """{r}.linked_incident_id, NULL, NULL, 'external_alert_' || {r}.review_status,
        'External alert #' || {r}.id || ' marked ' || {r}.review_status || '.',
        NULL, {r}.review_note, 'operator', {r}.reviewed_at"""
    connection.execute(
        f"INSERT INTO action_log ({columns}) "
        f"SELECT {review_fields.format(r='s')} FROM external_alerts AS s "
        "WHERE s.reviewed_at IS NOT NULL AND s.review_status != 'new'"
    )
    connection.execute(
        f"CREATE TRIGGER IF NOT EXISTS trg_action_log_external_alerts "
        f"AFTER UPDATE OF review_status, reviewed_at ON external_alerts "
        f"WHEN NEW.reviewed_at IS NOT NULL AND NEW.review_status != 'new' "
        f"AND NEW.reviewed_at IS NOT OLD.reviewed_at BEGIN "
        f"INSERT INTO action_log ({columns}) SELECT {review_fields.format(r='NEW')}; END"
    )

    connection.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_action_log_dispatch_settings
        AFTER UPDATE ON dispatch_settings BEGIN
            INSERT INTO action_log ({columns})
            VALUES (NULL, NULL, NULL, 'dispatch_settings_changed',
                'Dispatch settings changed: mode ' || NEW.mode
                  || ', paused ' || CASE NEW.paused WHEN 1 THEN 'yes' ELSE 'no' END
                  || ', minimum severity ' || NEW.minimum_severity || '.',
                NULL, NULL, NEW.updated_by, NEW.updated_at);
        END
        """
    )


def _migration_015_add_incident_vulnerable_groups(connection: sqlite3.Connection) -> None:
    """Add explicit vulnerability reporting; pre-existing incidents remain unselected."""
    if "vulnerable_groups" not in _table_columns(connection, "incidents"):
        connection.execute(
            """
            ALTER TABLE incidents
            ADD COLUMN vulnerable_groups TEXT NOT NULL DEFAULT '[]'
            """
        )


def _migration_016_create_recommendation_reservations(
    connection: sqlite3.Connection,
) -> None:
    """Create the simulated reservation ledger tied to approved recommendations.

    Copies stock already held by simulated response plans and approved
    recommendations (without completed/rejected plans) into active reservation
    rows so every resource keeps its reserved total after upgrade. Physical
    `resources.quantity_available` is never modified.
    """
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS recommendation_reservations (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            recommendation_id   INTEGER NOT NULL,
            resource_id         INTEGER NOT NULL,
            quantity            INTEGER NOT NULL CHECK (quantity > 0),
            status              TEXT NOT NULL DEFAULT 'active'
                                    CHECK (status IN ('active', 'released')),
            created_at          TEXT NOT NULL,
            released_at         TEXT,
            release_reason      TEXT
                                    CHECK (release_reason IS NULL OR release_reason IN
                                        ('plan_rejected', 'plan_completed',
                                         'plan_recalled', 'incident_resolved')),
            CHECK (
                (status = 'active' AND released_at IS NULL AND release_reason IS NULL)
                OR (status = 'released' AND released_at IS NOT NULL
                    AND release_reason IS NOT NULL)
            ),
            FOREIGN KEY (recommendation_id) REFERENCES recommendations (id),
            FOREIGN KEY (resource_id) REFERENCES resources (id)
        )
        """
    )
    connection.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_recommendation_reservations_active "
        "ON recommendation_reservations (recommendation_id, resource_id) "
        "WHERE status = 'active'"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_recommendation_reservations_resource "
        "ON recommendation_reservations (resource_id, status)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_recommendation_reservations_recommendation "
        "ON recommendation_reservations (recommendation_id, status)"
    )

    # Preserve stock already held by simulated response plans.
    connection.execute(
        """
        INSERT OR IGNORE INTO recommendation_reservations
            (recommendation_id, resource_id, quantity, status, created_at)
        SELECT rp.recommendation_id,
               rpi.resource_id,
               SUM(rpi.assigned_quantity),
               'active',
               COALESCE(rp.decided_at, rp.created_at)
        FROM response_plans rp
        JOIN response_plan_items rpi ON rpi.response_plan_id = rp.id
        WHERE rp.status = 'simulated'
        GROUP BY rp.recommendation_id, rpi.resource_id
        HAVING SUM(rpi.assigned_quantity) > 0
        """
    )
    # Also preserve stock held by approved recommendations without a finished/simulated plan.
    connection.execute(
        """
        INSERT OR IGNORE INTO recommendation_reservations
            (recommendation_id, resource_id, quantity, status, created_at)
        SELECT rec.id,
               ri.resource_id,
               SUM(ri.recommended_quantity),
               'active',
               COALESCE(rec.decided_at, rec.created_at)
        FROM recommendations rec
        JOIN recommendation_items ri ON ri.recommendation_id = rec.id
        WHERE rec.status = 'approved'
          AND NOT EXISTS (
              SELECT 1 FROM response_plans rp
              WHERE rp.recommendation_id = rec.id
                AND rp.status IN ('simulated', 'rejected', 'completed')
          )
        GROUP BY rec.id, ri.resource_id
        HAVING SUM(ri.recommended_quantity) > 0
        """
    )

    connection.execute("DROP TRIGGER IF EXISTS trg_action_log_action_history")
    connection.execute(
        """
        CREATE TRIGGER trg_action_log_action_history
        AFTER INSERT ON action_history BEGIN
            INSERT INTO action_log (
                incident_id, resource_id, recommendation_id, alert_type, message,
                operator_decision, note, actor, created_at
            )
            VALUES (
                NEW.incident_id,
                NULL,
                NEW.recommendation_id,
                'recommendation_' || NEW.decision,
                CASE
                    WHEN NEW.note LIKE 'system-auto:%'
                        THEN 'Recommendation #' || NEW.recommendation_id
                          || ' approved automatically by the AUTO simulation policy (no human review).'
                    WHEN NEW.decision = 'approved'
                        THEN 'Operator approved recommendation #' || NEW.recommendation_id
                          || '; virtual stock reserved in the simulation ledger (no real dispatch; operator identity not verified).'
                    ELSE 'Operator rejected recommendation #' || NEW.recommendation_id
                          || '; no stock reserved (operator identity not verified).'
                END,
                NEW.decision,
                NEW.note,
                CASE WHEN NEW.note LIKE 'system-auto:%' THEN 'system-auto' ELSE 'operator' END,
                NEW.created_at
            );
        END
        """
    )


MIGRATIONS: list[tuple[int, str, callable]] = [
    (1, "001_create_missing_tables", _migration_001_create_missing_tables),
    (2, "002_enforce_constraints_and_rebuild_legacy_tables", _migration_002_rebuild_legacy_tables_with_constraints),
    (3, "003_normalize_recommendation_items", _migration_003_normalize_recommendation_items),
    (4, "004_create_external_alert_tables", _migration_004_create_external_alert_tables),
    (5, "005_create_alert_assessments", _migration_005_create_alert_assessments),
    (6, "006_add_resource_coordinates_and_match_distances", _migration_006_add_resource_coordinates_and_match_distances),
    (7, "007_create_response_plan_simulation_tables", _migration_007_create_response_plan_simulation_tables),
    (8, "008_link_reviewed_alerts_to_incidents", _migration_008_link_reviewed_alerts_to_incidents),
    (9, "009_create_resource_change_history", _migration_009_create_resource_change_history),
    (10, "010_create_incident_updates", _migration_010_create_incident_updates),
    (11, "011_create_incident_agent_runs", _migration_011_create_incident_agent_runs),
    (12, "012_add_incident_event_and_hazard_signal_fields", _migration_012_add_incident_event_and_hazard_signal_fields),
    (13, "013_add_dispatch_mode_and_deployment_ledger", _migration_013_add_dispatch_mode_and_deployment_ledger),
    (14, "014_create_action_log", _migration_014_create_action_log),
    (15, "015_add_incident_vulnerable_groups", _migration_015_add_incident_vulnerable_groups),
    (16, "016_create_recommendation_reservations", _migration_016_create_recommendation_reservations),
]


def get_applied_versions(connection: sqlite3.Connection) -> set[int]:
    """Return the set of migration version numbers already recorded."""
    if "schema_migrations" not in _existing_tables(connection):
        return set()
    rows = connection.execute("SELECT version FROM schema_migrations").fetchall()
    return {row["version"] for row in rows}


def run_migrations(connection: sqlite3.Connection) -> list[int]:
    """Apply any pending migrations in version order, each inside a transaction.

    Returns the list of newly applied version numbers.
    """
    # Ensure schema_migrations exists before checking versions.
    connection.execute(CREATE_SCHEMA_MIGRATIONS_TABLE)
    connection.commit()

    applied = get_applied_versions(connection)
    newly_applied: list[int] = []

    for version, name, migrate_fn in MIGRATIONS:
        if version in applied:
            continue

        # SQLite requires foreign_keys = OFF while dropping/renaming parent tables
        # during a table rebuild, then PRAGMA foreign_key_check verifies integrity
        # before COMMIT. We always restore foreign_keys = ON afterward.
        needs_fk_off = version == 2
        if needs_fk_off:
            connection.execute("PRAGMA foreign_keys = OFF")

        try:
            connection.execute("BEGIN IMMEDIATE")
            migrate_fn(connection)
            connection.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, _utc_now_iso()),
            )
            connection.commit()
            newly_applied.append(version)
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.execute("PRAGMA foreign_keys = ON")

    return newly_applied

