"""Transaction-scoped row-level security helpers.

The app connects as the schema owner (which bypasses RLS) so it can provision
users. Before any user-data query, the service switches the current transaction
into the restricted ``expense_app`` role and sets ``app.user_id``. Both settings
are LOCAL to the transaction and automatically reset on commit or rollback.
"""

from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

APP_ROLE = "expense_app"


async def enforce_user_scope(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Restrict the rest of this transaction to one user at the database level."""
    await session.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))
    await session.execute(
        text("SELECT set_config('app.user_id', :user_id, true)"),
        {"user_id": str(user_id)},
    )
