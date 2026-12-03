"""read keys, demo flag and list indexes (incident-explorer)

Revision ID: 0002_read_keys
Revises: 0001_initial_capture_ingestion
Create Date: 2026-01-02
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_read_keys"
down_revision = "0001_initial_capture_ingestion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("read_key_hash", sa.Text(), nullable=True))
    op.add_column(
        "projects",
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_unique_constraint(
        "uq_projects_read_key_hash", "projects", ["read_key_hash"]
    )
    op.create_check_constraint(
        "ck_projects_keys_differ", "projects", "read_key_hash IS DISTINCT FROM key_hash"
    )
    op.create_index(
        "idx_incidents_list",
        "incidents",
        ["project_id", sa.text("opened_at DESC"), sa.text("id DESC")],
    )
    op.create_index(
        "idx_traces_list",
        "traces",
        ["project_id", sa.text("last_received_at DESC"), sa.text("id DESC")],
    )


def downgrade() -> None:
    op.drop_index("idx_traces_list", "traces")
    op.drop_index("idx_incidents_list", "incidents")
    op.drop_constraint("ck_projects_keys_differ", "projects")
    op.drop_constraint("uq_projects_read_key_hash", "projects")
    op.drop_column("projects", "is_demo")
    op.drop_column("projects", "read_key_hash")
