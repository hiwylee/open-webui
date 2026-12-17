"""Oracle metadata database support for sync and async SQLAlchemy engines."""

import json
import os

from sqlalchemy import JSON, Boolean, String, Table, Text, UniqueConstraint, case, event, func, literal, or_, type_coerce
from sqlalchemy.sql import quoted_name


def wallet_args():
    # Credentials are a pair. Never fill one half from the vector-store account.
    user, password = os.getenv('DATABASE_USER'), os.getenv('DATABASE_PASSWORD')
    if user is None and password is None:
        user, password = os.getenv('ORACLE_DB_USER'), os.getenv('ORACLE_DB_PASSWORD')
    elif not user or not password:
        raise ValueError('Set DATABASE_USER and DATABASE_PASSWORD together or omit both')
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
        for constraint in list(table.constraints):
            if isinstance(constraint, UniqueConstraint):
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
                    'name', 'type', 'role', 'status', 'resource_type', 'archived_by', 'deleted_by', 'invited_by'
                }:
                    column.type = String(4000)
