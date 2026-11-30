"""separate account-balance inclusion from statistics inclusion

Revision ID: 0003_balance_included
Revises: 0002_merchant_aliases
Create Date: 2026-11-30
"""

from __future__ import annotations

from alembic import op

revision = "0003_balance_included"
down_revision = "0002_merchant_aliases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {row[1] for row in bind.exec_driver_sql("PRAGMA table_info(transactions)")}
    if "balance_included" in columns:
        return
    bind.exec_driver_sql(
        "ALTER TABLE transactions ADD COLUMN balance_included BOOLEAN NOT NULL DEFAULT 1"
    )
    # Backfill rows that were already known not to move the balance.
    bind.exec_driver_sql(
        "UPDATE transactions SET balance_included = 0 "
        "WHERE duplicate_of_id IS NOT NULL "
        "OR review_reason IN ('platform_clearing', 'possible_duplicate') "
        "OR txn_type = 'reversal' OR is_deleted = 1"
    )


def downgrade() -> None:
    bind = op.get_bind()
    columns = {row[1] for row in bind.exec_driver_sql("PRAGMA table_info(transactions)")}
    if "balance_included" in columns:
        bind.exec_driver_sql("ALTER TABLE transactions DROP COLUMN balance_included")
