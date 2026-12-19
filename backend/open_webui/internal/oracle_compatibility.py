"""Oracle metadata database support for sync and async SQLAlchemy engines."""

import json
import logging
import os

from sqlalchemy import (
    JSON,
    Boolean,
    String,
    Table,
    Text,
    TypeDecorator,
    UniqueConstraint,
    case,
    event,
    func,
    literal,
    literal_column,
    or_,
    type_coerce,
)
from sqlalchemy.sql import quoted_name


# Columns upstream declares nullable although its API models require a string.
REQUIRED_TEXT = {
    'channel': {'name'},
    'chat': {'title'},
    'file': {'filename'},
    'folder': {'name'},
    'function': {'content'},
    'group': {'name', 'description'},
    'knowledge': {'name', 'description'},
    'memory': {'content'},
    'message': {'content'},
    'message_reaction': {'name'},
    'model': {'name'},
    'note': {'title'},
    'prompt': {'name', 'content'},
    'shared_chat': {'title'},
    'skill': {'name', 'content'},
    'tool': {'name', 'content'},
}


class _EmptyString(TypeDecorator):
    """Oracle stores '' as NULL. Read it back as the empty string the application saved."""

    cache_ok = True
    impl = Text

    def __init__(self, inner=None):
        super().__init__()
        self.inner = inner or Text()
        self.impl = self.inner

    def copy(self, **kwargs):
        return _EmptyString(self.inner)

    def process_result_value(self, value, dialect):
        return '' if value is None else value


log = logging.getLogger(__name__)
_shared_account_warned = False


def wallet_args():
    """Connection arguments for Oracle metadata in Wallet mode.

    ORACLE_METADATA_SHARE_VECTOR_ACCOUNT decides whether metadata may use the vector store's account:
    true allows it, false requires a separate DATABASE_USER, and unset allows it with a warning.
    """
    global _shared_account_warned
    share = os.getenv('ORACLE_METADATA_SHARE_VECTOR_ACCOUNT', '').strip().lower()
    if share not in ('', 'true', 'false'):
        raise ValueError('ORACLE_METADATA_SHARE_VECTOR_ACCOUNT must be true or false')
    # Credentials are a pair. Never fill one half from the vector-store account.
    user, password = os.getenv('DATABASE_USER'), os.getenv('DATABASE_PASSWORD')
    if user is None and password is None:
        user, password = os.getenv('ORACLE_DB_USER'), os.getenv('ORACLE_DB_PASSWORD')
    elif not user or not password:
        raise ValueError('Set DATABASE_USER and DATABASE_PASSWORD together or omit both')
    vector_user = os.getenv('ORACLE_DB_USER')
    if user and vector_user and user.upper() == vector_user.upper():
        if share == 'false':
            raise ValueError(
                'ORACLE_METADATA_SHARE_VECTOR_ACCOUNT=false requires DATABASE_USER and DATABASE_PASSWORD '
                'for a metadata owner other than ORACLE_DB_USER'
            )
        if not share and not _shared_account_warned:
            _shared_account_warned = True
            log.warning(
                'Oracle metadata shares the vector store account (ORACLE_DB_USER). Set DATABASE_USER and '
                'DATABASE_PASSWORD for a separate metadata owner, or ORACLE_METADATA_SHARE_VECTOR_ACCOUNT=true '
                'to keep sharing it. A later release will require one of them.'
            )
    args = {
        'user': user,
        'password': password,
        'dsn': os.getenv('ORACLE_DB_DSN'),
        'config_dir': os.getenv('ORACLE_WALLET_DIR'),
    }
    missing = [key for key, value in args.items() if not value]
    if missing:
        raise ValueError(f'Missing Oracle Wallet settings: {", ".join(missing)}')
    args['wallet_location'] = args['config_dir']
    args['wallet_password'] = os.getenv('ORACLE_WALLET_PASSWORD') or None
    return args


class _OracleJSONPath:
    def __init__(self, column, path='$'):
        self.column = column
        self.path = path

    def __getitem__(self, key):
        path = self.path
        for part in key if isinstance(key, tuple) else (key,):
            if isinstance(part, str):
                path += '.' + json.dumps(part, ensure_ascii=False)
            elif type(part) is int and part >= 0:
                path += f'[{part}]'
            else:
                raise ValueError('Invalid JSON path component')
        return _OracleJSONPath(self.column, path)

    def as_string(self):
        # Oracle requires a literal path. Let SQLAlchemy quote it at execution time.
        return func.json_value(self.column, literal(self.path, literal_execute=True), type_=String())

    def as_clob(self):
        # The default VARCHAR2(4000) result silently becomes NULL for longer values.
        # A stored object or array reads as its JSON, like the other databases.
        path = "'" + self.path.replace("'", "''") + "' RETURNING CLOB"
        return func.coalesce(
            func.json_value(self.column, literal_column(path), type_=Text()),
            func.json_query(self.column, literal_column(path + ' DISALLOW SCALARS'), type_=Text()),
            type_=Text(),
        )

    def exists(self):
        return func.json_exists(self.column, literal(self.path + '?(@.type() != "null")', literal_execute=True))

    def as_boolean(self):
        # JSON_VALUE alone returns the same string for true and "true".
        kind = func.json_value(self.column, literal(self.path + '.type()', literal_execute=True))
        scalar = self.as_string()
        value = case((kind == 'boolean', case((scalar == 'true', 1), (scalar == 'false', 0))))
        return type_coerce(value, _OracleBoolean())


class _OracleBoolean(Boolean):
    cache_ok = True

    class comparator_factory(Boolean.Comparator):
        def is_(self, value):
            if isinstance(value, bool):
                return self.expr == value
            return super().is_(value)

        def is_not(self, value):
            if isinstance(value, bool):
                return or_(self.expr != value, self.expr.is_(None))
            return super().is_not(value)


def may_be_empty(table, column):
    """Required text where the application legitimately saves ''. Tokens, states and references stay NOT NULL."""
    return (
        column in {'name', 'title', 'content'}
        or (table, column) == ('chat_message', 'role')  # Imported messages may lack a role
        or (column == 'user_id' and table in {'function_history', 'tool_history'})  # Built-ins have no owner
    )


def configure_metadata(metadata, json_field):
    class OracleJSON(json_field):
        cache_ok = True

        class comparator_factory(json_field.Comparator):
            def __getitem__(self, key):
                return _OracleJSONPath(self.expr)[key]

        def copy(self, **kwargs):
            return OracleJSON()

    class RequiredJSON(OracleJSON):
        # SQLAlchemy JSON stores Python None as JSON null by default.
        cache_ok = True
        should_evaluate_none = True

        def process_bind_param(self, value, dialect):
            return 'null' if value is None else super().process_bind_param(value, dialect)

        def copy(self, **kwargs):
            return RequiredJSON()

    # Models are loaded after engine initialization. Scope changes to their metadata.
    @event.listens_for(Table, 'after_parent_attach')
    def adapt_table(table, parent):
        if parent is not metadata:
            return
        if table.name.lower() in {'file', 'group', 'prompt', 'user'}:
            table.name = quoted_name(table.name, True)
        keys = set(table.primary_key.columns)
        fixed = set(keys)
        for constraint in list(table.constraints):
            if isinstance(constraint, UniqueConstraint):
                fixed.update(constraint.columns)
                if constraint.name == 'uq_channel_member_app':
                    # Oracle treats (channel, NULL) as a duplicate key, which limits a
                    # channel to one person. owui_0006 creates an equivalent index.
                    keys.update(constraint.columns)
                    table.constraints.remove(constraint)
                    continue
                if set(constraint.columns) == set(table.primary_key.columns):
                    table.constraints.remove(constraint)
                else:
                    keys.update(constraint.columns)
        for index in list(table.indexes):
            # Oracle ignores SQLite/PostgreSQL WHERE clauses, duplicating the full index.
            if index.name == 'ix_notification_unseen':
                table.indexes.remove(index)
                continue
            if tuple(index.columns) == tuple(table.primary_key.columns) and index.unique:
                table.indexes.remove(index)
            else:
                keys.update(index.columns)

        for column in table.columns:
            if isinstance(column.type, JSON):
                column.type = OracleJSON() if column.nullable else RequiredJSON()
            elif isinstance(column.type, Boolean):
                column.type = _OracleBoolean()
            elif isinstance(column.type, String) and column.type.length is None:
                # Composite indexes must fit in an Oracle index block. Keep long payloads as LOBs.
                if table.name == 'notification' and column.name == 'event_key':
                    column.type = String(512)
                elif column in keys or column.foreign_keys or column.name.endswith(('_id', '_type')):
                    column.type = String(255)
                elif not isinstance(column.type, Text) or column.name in {
                    'name',
                    'type',
                    'role',
                    'status',
                    'resource_type',
                    'archived_by',
                    'deleted_by',
                    'invited_by',
                }:
                    column.type = String(4000)

            if isinstance(column.type, String):
                # NOT NULL would reject the empty strings that the other databases accept.
                optional = not column.nullable and column not in fixed and may_be_empty(table.name, column.name)
                if optional:
                    column.nullable = True
                    column.info['oracle_empty'] = True
                if optional or column.name in REQUIRED_TEXT.get(table.name, ()):
                    column.type = _EmptyString(column.type)
