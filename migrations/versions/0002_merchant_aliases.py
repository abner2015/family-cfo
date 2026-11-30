"""merchant aliases and learned category mapping

Revision ID: 0002_merchant_aliases
Revises: 0001_initial
Create Date: 2026-11-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_merchant_aliases"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0001 materialises the current metadata on a fresh database, which may
    # already include this table.  Keep the migration safe for both fresh and
    # existing (0001-only) databases.
    bind = op.get_bind()
    tables = {
        row[0]
        for row in bind.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    if "merchant_aliases" in tables:
        return

    op.create_table(
        "merchant_aliases",
        sa.Column("id", sa.String(length=40), nullable=False),
        sa.Column("household_id", sa.String(length=40), nullable=False),
        sa.Column("pattern", sa.String(length=255), nullable=False),
        sa.Column("canonical_name", sa.String(length=160), nullable=False),
        sa.Column("category_id", sa.String(length=40), nullable=True),
        sa.Column("raw_example", sa.String(length=255), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("hit_count", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["household_id"], ["households.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["category_id"], ["transaction_categories.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("household_id", "pattern"),
    )
    op.create_index(
        "ix_merchant_aliases_household_id", "merchant_aliases", ["household_id"]
    )
    op.create_index(
        "ix_merchant_aliases_category_id", "merchant_aliases", ["category_id"]
    )
    op.create_index(
        "ix_merchant_alias_household_canonical",
        "merchant_aliases",
        ["household_id", "canonical_name"],
    )


def downgrade() -> None:
    op.drop_index("ix_merchant_alias_household_canonical", table_name="merchant_aliases")
    op.drop_index("ix_merchant_aliases_category_id", table_name="merchant_aliases")
    op.drop_index("ix_merchant_aliases_household_id", table_name="merchant_aliases")
    op.drop_table("merchant_aliases")
