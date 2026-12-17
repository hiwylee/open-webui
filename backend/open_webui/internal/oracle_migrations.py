"""Run versioned Oracle migrations without replaying SQLite/PostgreSQL history."""

import importlib
import logging
import pkgutil

from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, pool
from sqlalchemy.exc import DBAPIError

from open_webui.env import DATABASE_MIGRATION_URL, DATABASE_SCHEMA, DATABASE_URL, OPEN_WEBUI_DIR
from open_webui.internal.db import Base, oracle_engine_kwargs
from open_webui.internal.oracle_schema import verify_oracle_schema

log = logging.getLogger(__name__)
VERSION = 'owui_oracle_version'
LOCK = 'OWUI_ORACLE_LOCK'


def _tables(connection):
    return set(connection.exec_driver_sql('SELECT table_name FROM user_tables').scalars())


def _lock(connection):
    # Oracle DDL commits implicitly. Keep this lock on a different physical
    # session from Alembic until the last revision and its version row commit.
    if LOCK not in _tables(connection):
        try:
            connection.exec_driver_sql('CREATE TABLE owui_oracle_lock (id NUMBER PRIMARY KEY)')
        except DBAPIError as exc:
            if getattr(exc.orig.args[0], 'code', None) != 955 or LOCK not in _tables(connection):
                raise
    connection.exec_driver_sql('LOCK TABLE owui_oracle_lock IN EXCLUSIVE MODE WAIT 120')


def _check_owner(connection):
    user, owner = connection.exec_driver_sql(
        "SELECT USER, SYS_CONTEXT('USERENV','CURRENT_SCHEMA') FROM dual"
    ).one()
    if user != owner or user in {'SYS', 'SYSTEM', 'ADMIN'}:
        raise RuntimeError('Oracle migrations require a dedicated schema owner')
    if DATABASE_SCHEMA:
        rendered = connection.dialect.identifier_preparer.quote_schema(DATABASE_SCHEMA)
        expected = DATABASE_SCHEMA if rendered.startswith('"') else DATABASE_SCHEMA.upper()
        if owner != expected:
            raise RuntimeError('Connect as the DATABASE_SCHEMA owner for Oracle migrations')


def _adopt(connection, metadata, head):
    tables = _tables(connection)
    names = {name.lower() for name in tables}
    if 'alembic_version' in names:
        raise RuntimeError('Legacy Alembic history found. Review the existing schema before migrating.')
    if VERSION.upper() in tables:
        versions = connection.exec_driver_sql('SELECT version_num FROM owui_oracle_version').scalars().all()
        if versions:
            if versions == ['owui_0002']:
                verify_oracle_schema(connection, metadata, baseline=True)
            return None
    for legacy in ('pinned_note', 'config_old', 'chatidtag', 'document'):
        if legacy in names:
            raise RuntimeError(f'Legacy table {legacy} found. Review its data before adopting the Oracle baseline.')
    if not names.intersection(t.name.lower() for t in metadata.tables.values()):
        return None
    if head != 'owui_0005':
        raise RuntimeError('Adopt an unversioned schema with the original Oracle baseline before upgrading')
    missing = verify_oracle_schema(connection, metadata, allow_missing_indexes=True, baseline=True)
    log.info('Verified existing Oracle ORM tables before baseline adoption')
    return missing


def run_oracle_migrations(context):
    if not DATABASE_URL.startswith('oracle+oracledb://'):
        raise RuntimeError('Oracle migrations require an Oracle application URL')
    url = DATABASE_MIGRATION_URL.replace('oracle://', 'oracle+oracledb://', 1)
    if not url.startswith('oracle+oracledb://'):
        raise RuntimeError('Expected an Oracle migration URL')

    import open_webui.models

    for module in pkgutil.iter_modules(open_webui.models.__path__):
        importlib.import_module(f'open_webui.models.{module.name}')

    metadata = Base.metadata
    engine = create_engine(url, poolclass=pool.NullPool, arraysize=1000, **oracle_engine_kwargs(url))
    command = getattr(context.config.cmd_opts, 'cmd', None)
    action = command[0].__name__ if command else None
    if action == 'current':
        with engine.connect() as connection:
            _check_owner(connection)
            context.configure(connection=connection, version_table=VERSION, dont_mutate=True)
            context.run_migrations()
        return
    if action != 'upgrade' and not context.config.attributes.get('oracle_startup'):
        raise RuntimeError('Oracle migration supports online upgrade and current only')
    upstream = ScriptDirectory(str(OPEN_WEBUI_DIR / 'migrations')).get_current_head()
    if upstream != 'f83db73206ad':
        raise RuntimeError('New upstream migrations detected. Review the Oracle revision chain before startup.')
    head = context.get_head_revision()
    with engine.connect() as guard:
        _check_owner(guard)
        _lock(guard)
        with engine.connect() as connection:
            _check_owner(connection)
            missing = _adopt(connection, metadata, head)
            connection.commit()
            verified = False

            def check_head(*, heads, **kwargs):
                # Alembic invokes this inside the transaction that records
                # the revision. Only the head must match the current ORM.
                nonlocal verified
                if set(heads) == {'owui_0002'} and missing != set():
                    verify_oracle_schema(connection, metadata, baseline=True)
                if not verified and set(heads) == {head}:
                    verify_oracle_schema(connection, metadata)
                    verified = True

            context.configure(
                connection=connection,
                target_metadata=metadata,
                version_table=VERSION,
                transaction_per_migration=True,
                adopt_existing=missing is not None,
                missing_indexes=missing,
                on_version_apply=check_head,
            )
            with context.begin_transaction():
                context.run_migrations()
            # The callback is not invoked for an already-current schema.
            check_head(heads=context.get_context().get_current_heads())
