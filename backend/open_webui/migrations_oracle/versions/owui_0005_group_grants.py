"""Store additional membership grants as JSON in a nullable CLOB."""

from alembic import op

revision = 'owui_0005'
down_revision = 'owui_0004'
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    exists = connection.exec_driver_sql(
        "SELECT 1 FROM user_tab_columns WHERE table_name='GROUP_MEMBER' AND column_name='EXTRA_OAUTH_PROVIDERS'"
    ).scalar()
    if not exists:
        connection.exec_driver_sql('ALTER TABLE group_member ADD (extra_oauth_providers CLOB)')


def downgrade():
    raise RuntimeError('Restore a verified backup to retain grant sources.')
