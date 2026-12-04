"""test_artifacts accept the checkout_debits_once invariant (business-invariant-engine)

Revision ID: 0004_invariant_artifacts
Revises: 0003_verification
Create Date: 2026-12-04
"""

from alembic import op

revision = "0004_invariant_artifacts"
down_revision = "0003_verification"
branch_labels = None
depends_on = None

_NAME = "test_artifacts_invariant_id_check"


def _replace(check: str) -> None:
    op.execute(f"ALTER TABLE test_artifacts DROP CONSTRAINT {_NAME}")
    op.execute(f"ALTER TABLE test_artifacts ADD CONSTRAINT {_NAME} CHECK ({check})")


def upgrade() -> None:
    _replace("invariant_id IN ('failed_checkout_keeps_balance','checkout_debits_once')")


def downgrade() -> None:
    # Fails if checkout_debits_once artifacts exist; delete them before downgrading.
    _replace("invariant_id = 'failed_checkout_keeps_balance'")
