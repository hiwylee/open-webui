"""Oracle-only Alembic environment. The legacy SQL migrations are a separate graph."""

from alembic import context

from open_webui.internal.oracle_migrations import run_oracle_migrations

if context.is_offline_mode():
    raise RuntimeError('Oracle migration requires a live connection for schema verification')

run_oracle_migrations(context)
