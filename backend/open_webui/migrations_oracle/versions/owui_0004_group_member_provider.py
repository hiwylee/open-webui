"""Record OAuth membership ownership without guessing the source of old grants."""

from alembic import op

revision = 'owui_0004'
down_revision = 'owui_0003'
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    exists = connection.exec_driver_sql(
        "SELECT 1 FROM user_tab_columns WHERE table_name='GROUP_MEMBER' AND column_name='OAUTH_PROVIDER'"
    ).scalar()
    if not exists:
        connection.exec_driver_sql('ALTER TABLE group_member ADD (oauth_provider VARCHAR2(255 CHAR))')


def downgrade():
    raise RuntimeError('Restore a verified backup to retain membership provenance.')
