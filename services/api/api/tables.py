"""SQLAlchemy Core tables. Must mirror alembic/versions/ (the source of truth)."""

from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    Table,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TIMESTAMP, UUID

metadata = MetaData()
_TZ = TIMESTAMP(timezone=True)

projects = Table(
    "projects",
    metadata,
    Column(
        "id",
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    ),
    Column("name", Text, nullable=False, unique=True),
    Column("key_hash", Text, nullable=False, unique=True),
    Column("created_at", _TZ, nullable=False, server_default=func.now()),
    Column("read_key_hash", Text),
    Column("is_demo", Boolean, nullable=False, server_default=false()),
    UniqueConstraint("read_key_hash", name="uq_projects_read_key_hash"),
    CheckConstraint(
        "read_key_hash IS DISTINCT FROM key_hash", name="ck_projects_keys_differ"
    ),
)

traces = Table(
    "traces",
    metadata,
    Column(
        "project_id",
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("id", UUID(as_uuid=True), nullable=False),
    Column("started_at", _TZ),
    Column("ended_at", _TZ),
    Column("last_received_at", _TZ, nullable=False),
    Column("status", Integer),
    Column("completeness", Text, nullable=False, server_default="incomplete"),
    Column("anomalies", ARRAY(Text), nullable=False, server_default="{}"),
    Column("out_of_order_count", Integer, nullable=False, server_default="0"),
    Column("max_sequence_seen", Integer, nullable=False, server_default="0"),
    PrimaryKeyConstraint("project_id", "id"),
    CheckConstraint("completeness IN ('complete', 'incomplete')"),
    Index("uq_traces_id", "id", unique=True),
    Index("idx_traces_last_received_at", "last_received_at"),
)
Index(
    "idx_traces_list",
    traces.c.project_id,
    traces.c.last_received_at.desc(),
    traces.c.id.desc(),
)

events = Table(
    "events",
    metadata,
    Column("project_id", UUID(as_uuid=True), nullable=False),
    Column("event_id", UUID(as_uuid=True), nullable=False),
    Column("trace_id", UUID(as_uuid=True), nullable=False),
    Column("sequence", Integer, nullable=False),
    Column("type", Text, nullable=False),
    Column("operation", Text, nullable=False),
    Column("safe_payload", JSONB, nullable=False, server_default=text("'{}'")),
    Column("missing_fields", JSONB, nullable=False, server_default=text("'[]'")),
    Column("recorded_at", _TZ, nullable=False),
    Column("received_at", _TZ, nullable=False),
    Column("parent_event_id", UUID(as_uuid=True)),  # no FK: late parents (R13.5)
    PrimaryKeyConstraint("project_id", "event_id"),
    ForeignKeyConstraint(
        ["project_id", "trace_id"],
        ["traces.project_id", "traces.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint("sequence >= 1"),
    CheckConstraint(
        "type IN ('request_start','domain_event','state_snapshot',"
        "'exception','request_end')"
    ),
    Index(
        "idx_events_timeline",
        "project_id",
        "trace_id",
        "sequence",
        "received_at",
        "event_id",
    ),
    Index("idx_events_received_at", "received_at"),
)

incidents = Table(
    "incidents",
    metadata,
    Column(
        "id",
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    ),
    Column("project_id", UUID(as_uuid=True), nullable=False),
    Column("trace_id", UUID(as_uuid=True), nullable=False),
    Column("status", Text, nullable=False, server_default="OPEN"),
    Column("trigger", Text, nullable=False),
    Column("invariant_id", Text),
    Column("opened_at", _TZ, nullable=False),
    Column("last_seen_at", _TZ, nullable=False),
    UniqueConstraint("project_id", "trace_id"),
    UniqueConstraint("project_id", "id", name="uq_incidents_project_id_id"),
    ForeignKeyConstraint(
        ["project_id", "trace_id"],
        ["traces.project_id", "traces.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint("status IN ('OPEN')"),
    CheckConstraint("trigger IN ('exception','http_5xx','invariant_violation')"),
)
Index(
    "idx_incidents_list",
    incidents.c.project_id,
    incidents.c.opened_at.desc(),
    incidents.c.id.desc(),
)


def _owned(name: str, *cols: Any) -> Table:
    """Tenant table with PK ``(project_id, id)`` (migration 0003)."""
    return Table(
        name,
        metadata,
        Column("project_id", UUID(as_uuid=True), nullable=False),
        Column(
            "id",
            UUID(as_uuid=True),
            nullable=False,
            server_default=func.gen_random_uuid(),
        ),
        *cols,
        Column("created_at", _TZ, nullable=False),
        PrimaryKeyConstraint("project_id", "id"),
    )


def _fk_incident() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["project_id", "incident_id"],
        ["incidents.project_id", "incidents.id"],
        ondelete="CASCADE",
    )


analyses = _owned(
    "analyses",
    Column("incident_id", UUID(as_uuid=True), nullable=False),
    Column("root_cause", Text, nullable=False),
    Column(
        "evidence_event_ids",
        ARRAY(UUID(as_uuid=True)),
        nullable=False,
        server_default="{}",
    ),
    Column("confidence", Text, nullable=False),
    Column("missing_context", ARRAY(Text), nullable=False, server_default="{}"),
    Column("suggested_fix", Text, nullable=False, server_default=""),
    Column("source", Text, nullable=False),
    Column("llm_attempted", Boolean, nullable=False),
    _fk_incident(),
    CheckConstraint("confidence IN ('low','medium','high')"),
    CheckConstraint("source IN ('llm','rules')"),
)
Index(
    "idx_analyses_incident",
    analyses.c.project_id,
    analyses.c.incident_id,
    analyses.c.created_at.desc(),
)
Index(
    "idx_analyses_quota",
    analyses.c.project_id,
    analyses.c.created_at,
    postgresql_where=analyses.c.llm_attempted,
)

test_artifacts = _owned(
    "test_artifacts",
    Column("incident_id", UUID(as_uuid=True), nullable=False),
    Column("adapter", Text, nullable=False),
    Column("invariant_id", Text, nullable=False),
    Column("fixture", JSONB, nullable=False),
    Column("code", Text, nullable=False),
    Column("test_hash", Text, nullable=False),
    Column("fixture_hash", Text, nullable=False),
    _fk_incident(),
    CheckConstraint("adapter = 'checkout_v1'"),
    CheckConstraint(
        "invariant_id IN ('failed_checkout_keeps_balance','checkout_debits_once')",
        name="test_artifacts_invariant_id_check",
    ),
    CheckConstraint("test_hash ~ '^[0-9a-f]{64}$'"),
    CheckConstraint("fixture_hash ~ '^[0-9a-f]{64}$'"),
)
Index(
    "idx_test_artifacts_incident",
    test_artifacts.c.project_id,
    test_artifacts.c.incident_id,
    test_artifacts.c.created_at.desc(),
)

verifications = _owned(
    "verifications",
    Column("test_artifact_id", UUID(as_uuid=True), nullable=False),
    Column("verdict", Text, nullable=False),
    Column("buggy_run", JSONB, nullable=False),
    Column("fixed_run", JSONB, nullable=False),
    Column("started_at", _TZ, nullable=False),
    Column("finished_at", _TZ, nullable=False),
    ForeignKeyConstraint(
        ["project_id", "test_artifact_id"],
        ["test_artifacts.project_id", "test_artifacts.id"],
        ondelete="CASCADE",
    ),
    CheckConstraint("verdict IN ('VERIFIED','NOT_VERIFIED','INCONCLUSIVE')"),
)
Index(
    "idx_verifications_test",
    verifications.c.project_id,
    verifications.c.test_artifact_id,
    verifications.c.created_at.desc(),
)
Index("idx_verifications_quota", verifications.c.project_id, verifications.c.created_at)
