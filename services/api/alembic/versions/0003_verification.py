"""analyses, test artifacts and verifications (incident-to-verification)

Revision ID: 0003_verification
Revises: 0002_read_keys
Create Date: 2026-12-02
"""

from alembic import op

revision = "0003_verification"
down_revision = "0002_read_keys"
branch_labels = None
depends_on = None

_UPGRADE = [
    # target of the composite FKs below; incidents.id is already unique
    "ALTER TABLE incidents ADD CONSTRAINT uq_incidents_project_id_id "
    "UNIQUE (project_id, id)",
    """CREATE TABLE analyses (
  project_id         uuid        NOT NULL,
  id                 uuid        NOT NULL DEFAULT gen_random_uuid(),
  incident_id        uuid        NOT NULL,
  root_cause         text        NOT NULL,
  evidence_event_ids uuid[]      NOT NULL DEFAULT '{}',
  confidence         text        NOT NULL
    CHECK (confidence IN ('low','medium','high')),
  missing_context    text[]      NOT NULL DEFAULT '{}',
  suggested_fix      text        NOT NULL DEFAULT '',
  source             text        NOT NULL CHECK (source IN ('llm','rules')),
  llm_attempted      boolean     NOT NULL,
  created_at         timestamptz NOT NULL,
  PRIMARY KEY (project_id, id),
  FOREIGN KEY (project_id, incident_id)
    REFERENCES incidents (project_id, id) ON DELETE CASCADE
)""",
    "CREATE INDEX idx_analyses_incident "
    "ON analyses (project_id, incident_id, created_at DESC)",
    "CREATE INDEX idx_analyses_quota "
    "ON analyses (project_id, created_at) WHERE llm_attempted",
    """CREATE TABLE test_artifacts (
  project_id   uuid        NOT NULL,
  id           uuid        NOT NULL DEFAULT gen_random_uuid(),
  incident_id  uuid        NOT NULL,
  adapter      text        NOT NULL CHECK (adapter = 'checkout_v1'),
  invariant_id text        NOT NULL
    CHECK (invariant_id = 'failed_checkout_keeps_balance'),
  fixture      jsonb       NOT NULL,
  code         text        NOT NULL,
  test_hash    text        NOT NULL CHECK (test_hash ~ '^[0-9a-f]{64}$'),
  fixture_hash text        NOT NULL CHECK (fixture_hash ~ '^[0-9a-f]{64}$'),
  created_at   timestamptz NOT NULL,
  PRIMARY KEY (project_id, id),
  FOREIGN KEY (project_id, incident_id)
    REFERENCES incidents (project_id, id) ON DELETE CASCADE
)""",
    "CREATE INDEX idx_test_artifacts_incident "
    "ON test_artifacts (project_id, incident_id, created_at DESC)",
    """CREATE TABLE verifications (
  project_id       uuid        NOT NULL,
  id               uuid        NOT NULL DEFAULT gen_random_uuid(),
  test_artifact_id uuid        NOT NULL,
  verdict          text        NOT NULL
    CHECK (verdict IN ('VERIFIED','NOT_VERIFIED','INCONCLUSIVE')),
  buggy_run        jsonb       NOT NULL,
  fixed_run        jsonb       NOT NULL,
  started_at       timestamptz NOT NULL,
  finished_at      timestamptz NOT NULL,
  created_at       timestamptz NOT NULL,
  PRIMARY KEY (project_id, id),
  FOREIGN KEY (project_id, test_artifact_id)
    REFERENCES test_artifacts (project_id, id) ON DELETE CASCADE
)""",
    "CREATE INDEX idx_verifications_test "
    "ON verifications (project_id, test_artifact_id, created_at DESC)",
    "CREATE INDEX idx_verifications_quota ON verifications (project_id, created_at)",
]


def upgrade() -> None:
    for sql in _UPGRADE:
        op.execute(sql)


def downgrade() -> None:
    op.execute("DROP TABLE verifications")
    op.execute("DROP TABLE test_artifacts")
    op.execute("DROP TABLE analyses")
    op.execute("ALTER TABLE incidents DROP CONSTRAINT uq_incidents_project_id_id")
