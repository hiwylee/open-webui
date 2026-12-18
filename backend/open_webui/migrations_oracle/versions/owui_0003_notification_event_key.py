"""Match the 512-character notification key limit without truncating stored keys."""

from alembic import op

revision = 'owui_0003'
down_revision = 'owui_0002'
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    dtype, unit, size = connection.exec_driver_sql(
        'SELECT data_type, char_used, char_length FROM user_tab_columns '
        "WHERE table_name = 'NOTIFICATION' AND column_name = 'EVENT_KEY'"
    ).one()
    if dtype != 'VARCHAR2' or unit != 'C' or size < 255:
        raise RuntimeError('Unexpected notification.event_key definition. Verify the Oracle baseline.')
    if size < 512:
        connection.exec_driver_sql('ALTER TABLE notification MODIFY (event_key VARCHAR2(512 CHAR))')


def downgrade():
    raise RuntimeError('Shrinking event keys could lose data. Restore a verified backup.')
