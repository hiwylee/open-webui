"""Match the other databases where Oracle treats NULL and the empty string differently."""

from alembic import op

revision = 'owui_0006'
down_revision = 'owui_0005'
branch_labels = None
depends_on = None

# Oracle stores '' as NULL, so NOT NULL rejects empty text. The ORM reads it back as ''.
EMPTY_TEXT = (
    ('APP', 'NAME'),
    ('ARTIFACT', 'TITLE'),
    ('AUTOMATION', 'NAME'),
    ('CALENDAR', 'NAME'),
    ('CALENDAR_EVENT', 'TITLE'),
    ('CANVAS', 'TITLE'),
    ('CHANNEL_WEBHOOK', 'NAME'),
    ('CHAT_MESSAGE', 'ROLE'),
    ('comment', 'CONTENT'),
    ('FUNCTION', 'NAME'),
    ('FUNCTION_HISTORY', 'USER_ID'),
    ('NOTE_HISTORY', 'TITLE'),
    ('TASK', 'TITLE'),
    ('TEAM', 'NAME'),
    ('TOOL_HISTORY', 'USER_ID'),
    ('user', 'NAME'),
)


def upgrade():
    # DDL commits implicitly. Every step checks the catalog so that an interrupted run can resume.
    connection = op.get_bind()
    rows = connection.exec_driver_sql
    existing = set(rows('SELECT index_name FROM user_indexes').scalars())

    if 'UQ_USER_EMAIL_LOWER' not in existing:
        duplicates = rows(
            'SELECT count(*) FROM (SELECT LOWER(email) FROM "user" WHERE email IS NOT NULL '
            'GROUP BY LOWER(email) HAVING count(*) > 1)'
        ).scalar_one()
        if duplicates:
            raise RuntimeError(
                f'{duplicates} user emails differ only in letter case. Merge or remove the duplicate users, '
                'then rerun the migration.'
            )
        rows('CREATE UNIQUE INDEX uq_user_email_lower ON "user" (LOWER(email))')

    # A unique key with some NULL columns still rejects duplicates on Oracle, so the
    # original constraint allowed one human member (app_id IS NULL) per channel.
    # An adopted schema may use another name for it.
    columns = {}
    for constraint, column in rows(
        'SELECT c.constraint_name, m.column_name FROM user_constraints c '
        'JOIN user_cons_columns m ON m.constraint_name = c.constraint_name '
        "WHERE c.table_name = 'CHANNEL_MEMBER' AND c.constraint_type = 'U'"
    ):
        columns.setdefault(constraint, set()).add(column)
    for constraint, members in columns.items():
        if members == {'CHANNEL_ID', 'APP_ID'}:
            rows(f'ALTER TABLE channel_member DROP CONSTRAINT "{constraint}" DROP INDEX')
            # A renamed constraint keeps the original name of its index.
            existing = set(rows('SELECT index_name FROM user_indexes').scalars())
    if 'UQ_CHANNEL_MEMBER_APP' not in existing:
        rows(
            'CREATE UNIQUE INDEX uq_channel_member_app ON channel_member '
            '(CASE WHEN app_id IS NOT NULL THEN channel_id END, app_id)'
        )

    required = set(
        map(tuple, rows("SELECT table_name, column_name FROM user_tab_columns WHERE nullable = 'N'"))
    )
    for table, column in EMPTY_TEXT:
        if (table, column) in required:
            rows(f'ALTER TABLE "{table}" MODIFY ("{column}" NULL)')


def downgrade():
    raise RuntimeError('Empty text saved since the upgrade would violate NOT NULL. Restore a verified backup.')
