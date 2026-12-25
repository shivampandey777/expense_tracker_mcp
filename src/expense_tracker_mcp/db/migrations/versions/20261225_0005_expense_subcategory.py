"""add subcategory to expenses and recurring templates

Revision ID: 0005_expense_subcategory
Revises: 0004_budgets_recurring
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_expense_subcategory"
down_revision: str | Sequence[str] | None = "0004_budgets_recurring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "expenses",
        sa.Column("subcategory", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_expenses_user_category_subcategory_occurred",
        "expenses",
        ["user_id", "category", "subcategory", "occurred_on"],
        unique=False,
    )
    op.add_column(
        "recurring_expenses",
        sa.Column("subcategory", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("recurring_expenses", "subcategory")
    op.drop_index(
        "ix_expenses_user_category_subcategory_occurred", table_name="expenses"
    )
    op.drop_column("expenses", "subcategory")
