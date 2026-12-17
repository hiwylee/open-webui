"""Oracle metadata database support for sync and async SQLAlchemy engines."""

import os

from sqlalchemy import JSON, String, Table, Text, UniqueConstraint, event
from sqlalchemy.sql import quoted_name


def wallet_args():
    args = {
        'user': os.getenv('DATABASE_USER') or os.getenv('ORACLE_DB_USER'),
        'password': os.getenv('DATABASE_PASSWORD') or os.getenv('ORACLE_DB_PASSWORD'),
        'dsn': os.getenv('ORACLE_DB_DSN'),
        'config_dir': os.getenv('ORACLE_WALLET_DIR'),
    }
    missing = [key for key, value in args.items() if not value]
    if missing:
        raise ValueError(f'Missing Oracle Wallet settings: {", ".join(missing)}')
    args['wallet_location'] = args['config_dir']
    args['wallet_password'] = os.getenv('ORACLE_WALLET_PASSWORD') or None
    return args


def configure_metadata(metadata, json_field):
    # Models are loaded after engine initialization. Scope changes to their metadata.
    @event.listens_for(Table, 'after_parent_attach')
    def adapt_table(table, parent):
        if parent is not metadata:
            return
        if table.name.lower() in {'file', 'group', 'prompt', 'user'}:
            table.name = quoted_name(table.name, True)
        for column in table.columns:
            if isinstance(column.type, JSON):
                column.type = json_field()
            elif isinstance(column.type, Text):
                # Keep long content as CLOB. Oracle requires comparable keys.
                if column.primary_key or column.index or column.unique or column.foreign_keys:
                    column.type = String(4000)
            elif isinstance(column.type, String) and column.type.length is None:
                column.type = String(4000)
        for constraint in list(table.constraints):
            if isinstance(constraint, UniqueConstraint) and set(constraint.columns) == set(table.primary_key.columns):
                table.constraints.remove(constraint)
