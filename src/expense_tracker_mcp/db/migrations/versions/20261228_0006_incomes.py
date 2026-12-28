"""add incomes with RLS

Revision ID: 0006_incomes
Revises: 0005_expense_subcategory
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_incomes"
down_revision: str | Sequence[str] | None = "0005_expense_subcategory"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "incomes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("client_request_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("amount_minor > 0", name="ck_incomes_amount_positive"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_incomes_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "client_request_id",
            name="uq_incomes_user_client_request",
        ),
    )
    op.create_index(
        "ix_incomes_user_occurred",
        "incomes",
        ["user_id", "occurred_on", "id"],
        unique=False,
    )
    op.create_index(
        "ix_incomes_user_category_occurred",
        "incomes",
        ["user_id", "category", "occurred_on"],
        unique=False,
    )

    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON incomes TO expense_app")
    op.execute("ALTER TABLE incomes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE incomes FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY incomes_self_access ON incomes
        FOR ALL TO expense_app
        USING (user_id = app_current_user_id())
        WITH CHECK (user_id = app_current_user_id())
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS incomes_self_access ON incomes")
    op.execute("ALTER TABLE incomes NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE incomes DISABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL PRIVILEGES ON incomes FROM expense_app")
    op.drop_index("ix_incomes_user_category_occurred", table_name="incomes")
    op.drop_index("ix_incomes_user_occurred", table_name="incomes")
    op.drop_table("incomes")
