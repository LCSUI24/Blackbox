"""initial capture-and-ingestion schema (DDL from design.md)

Revision ID: 0001_initial_capture_ingestion
Revises:
Create Date: 2026-01-01
"""

from alembic import op

revision = "0001_initial_capture_ingestion"
down_revision = None
branch_labels = None
depends_on = None

_UPGRADE = [
    'CREATE EXTENSION IF NOT EXISTS "pgcrypto"',
    """
    CREATE TABLE projects (
        id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        name        TEXT NOT NULL UNIQUE,
        key_hash    TEXT NOT NULL UNIQUE,
        created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE traces (
        project_id         UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        id                 UUID NOT NULL,
        started_at         TIMESTAMPTZ,
        ended_at           TIMESTAMPTZ,
        last_received_at   TIMESTAMPTZ NOT NULL,
        status             INTEGER,
        completeness       TEXT NOT NULL DEFAULT 'incomplete'
                           CHECK (completeness IN ('complete', 'incomplete')),
        anomalies          TEXT[] NOT NULL DEFAULT '{}',
        out_of_order_count INTEGER NOT NULL DEFAULT 0,
        max_sequence_seen  INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (project_id, id)
    )
    """,
    # Same trace UUID in two projects is impossible at the DB level (R16.2).
    "CREATE UNIQUE INDEX uq_traces_id ON traces (id)",
    "CREATE INDEX idx_traces_last_received_at ON traces (last_received_at)",
    """
    CREATE TABLE events (
        project_id      UUID NOT NULL,
        event_id        UUID NOT NULL,
        trace_id        UUID NOT NULL,
        sequence        INTEGER NOT NULL CHECK (sequence >= 1),
        type            TEXT NOT NULL CHECK (type IN
                         ('request_start','domain_event','state_snapshot',
                          'exception','request_end')),
        operation       TEXT NOT NULL,
        safe_payload    JSONB NOT NULL DEFAULT '{}',
        missing_fields  JSONB NOT NULL DEFAULT '[]',
        recorded_at     TIMESTAMPTZ NOT NULL,
        received_at     TIMESTAMPTZ NOT NULL,
        parent_event_id UUID,
        PRIMARY KEY (project_id, event_id),
        FOREIGN KEY (project_id, trace_id)
            REFERENCES traces (project_id, id) ON DELETE CASCADE
    )
    """,
    """
    CREATE INDEX idx_events_timeline
        ON events (project_id, trace_id, sequence, received_at, event_id)
    """,
    "CREATE INDEX idx_events_received_at ON events (received_at)",
    """
    CREATE TABLE incidents (
        id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        project_id    UUID NOT NULL,
        trace_id      UUID NOT NULL,
        status        TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN')),
        trigger       TEXT NOT NULL
                      CHECK (trigger IN ('exception','http_5xx','invariant_violation')),
        invariant_id  TEXT,
        opened_at     TIMESTAMPTZ NOT NULL,
        last_seen_at  TIMESTAMPTZ NOT NULL,
        UNIQUE (project_id, trace_id),
        FOREIGN KEY (project_id, trace_id)
            REFERENCES traces (project_id, id) ON DELETE CASCADE
    )
    """,
]


def upgrade() -> None:
    for stmt in _UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    # pgcrypto is left installed: it may predate this migration.
    for table in ("incidents", "events", "traces", "projects"):
        op.execute(f"DROP TABLE IF EXISTS {table}")
