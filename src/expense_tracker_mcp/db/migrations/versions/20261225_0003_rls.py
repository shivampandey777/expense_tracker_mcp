"""add row-level security and non-owner app role

Revision ID: 0003_rls_hardening
Revises: 0002_expenses_preferences
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0003_rls_hardening"
down_revision: str | Sequence[str] | None = "0002_expenses_preferences"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = (
    ("users", "id", "users_self_access"),
    ("user_preferences", "user_id", "user_preferences_self_access"),
    ("expenses", "user_id", "expenses_self_access"),
)


def upgrade() -> None:
    # Non-login, non-owner role used via SET LOCAL ROLE inside app transactions.
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'expense_app') THEN
                CREATE ROLE expense_app NOLOGIN NOSUPERUSER NOCREATEDB
                    NOCREATEROLE NOBYPASSRLS;
            END IF;
        END $$;
        """
    )
    # The connecting owner must be able to switch into the restricted role.
    op.execute(
        """
        DO $$
        BEGIN
            EXECUTE format('GRANT expense_app TO %I', current_user);
        END $$;
        """
    )
    op.execute("GRANT USAGE ON SCHEMA public TO expense_app")
    op.execute("GRANT SELECT, UPDATE ON users TO expense_app")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON user_preferences TO expense_app"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON expenses TO expense_app")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_current_user_id() RETURNS uuid
        LANGUAGE sql STABLE
        AS $$ SELECT NULLIF(current_setting('app.user_id', true), '')::uuid $$;
        """
    )

    for table, column, policy in _TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY {policy} ON {table}
            FOR ALL TO expense_app
            USING ({column} = app_current_user_id())
            WITH CHECK ({column} = app_current_user_id())
            """
        )


def downgrade() -> None:
    for table, _column, policy in reversed(_TABLES):
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION IF EXISTS app_current_user_id()")
    op.execute("REVOKE ALL PRIVILEGES ON users FROM expense_app")
    op.execute("REVOKE ALL PRIVILEGES ON user_preferences FROM expense_app")
    op.execute("REVOKE ALL PRIVILEGES ON expenses FROM expense_app")
    op.execute("REVOKE USAGE ON SCHEMA public FROM expense_app")
