"""Run versioned Oracle migrations without replaying SQLite/PostgreSQL history."""

import importlib
import logging
import pkgutil

from alembic.script import ScriptDirectory
from sqlalchemy import CheckConstraint, create_engine, pool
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


def _check_version(connection):
    # The frozen DDL uses boolean expressions, which Oracle added in 23ai.
    version = connection.dialect.server_version_info
    if version and version[0] < 23:
        raise RuntimeError(f'Oracle metadata requires Database 23ai or later, found {version[0]}')


def _identity(connection):
    return connection.exec_driver_sql(
        "SELECT SYS_CONTEXT('USERENV','DB_UNIQUE_NAME'), SYS_CONTEXT('USERENV','CON_NAME'), "
        "SYS_CONTEXT('USERENV','CURRENT_SCHEMA') FROM dual"
    ).one()


def _check_same_database(connection):
    """DATABASE_MIGRATION_URL may use another route or account, but not another database."""
    if DATABASE_MIGRATION_URL == DATABASE_URL:
        return
    engine = create_engine(DATABASE_URL, poolclass=pool.NullPool, **oracle_engine_kwargs(DATABASE_URL))
    with engine.connect() as application:
        expected, actual = _identity(application), _identity(connection)
    if tuple(expected[:2]) != tuple(actual[:2]):
        raise RuntimeError('DATABASE_MIGRATION_URL and DATABASE_URL point to different Oracle databases')
    if not DATABASE_SCHEMA and expected[2] != actual[2]:
        raise RuntimeError('Oracle application and migration schemas differ. Set DATABASE_SCHEMA to the owner.')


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


def _interrupted_tables(connection, metadata, frozen):
    """Tables that an interrupted owui_0001 left behind, or None when their origin is uncertain.

    Call only under the migration lock with an empty version table. All conditions
    must hold. Otherwise the ordinary adoption checks decide, and nothing is created.
    """
    created = dict(
        connection.exec_driver_sql("SELECT object_name, created FROM user_objects WHERE object_type = 'TABLE'")
        .tuples()
        .all()
    )
    present = [name for name in frozen if name in created]
    # The DDL runs in a fixed order, so a crash can only leave a prefix of it.
    if not present or present != frozen[: len(present)]:
        return None
    # Alembic creates the version table first. Older tables are not from this migration.
    if any(created[name] < created[VERSION.upper()] for name in present):
        return None
    # The application starts only after the last revision. Any row means another origin.
    quote = connection.dialect.identifier_preparer.quote_identifier
    for name in present:
        if connection.exec_driver_sql(f'SELECT 1 FROM {quote(name)} FETCH FIRST 1 ROWS ONLY').first():
            return None
    # The adoption checks tolerate extra nullable columns and indexes. A leftover has none.
    columns, indexes = {}, set()
    for table, column in connection.exec_driver_sql('SELECT table_name, column_name FROM user_tab_columns'):
        columns.setdefault(table, set()).add(column)
    for (table,) in connection.exec_driver_sql(
        "SELECT table_name FROM user_indexes i WHERE index_type <> 'LOB' AND NOT EXISTS "
        '(SELECT 1 FROM user_constraints c WHERE c.index_name = i.index_name)'
    ):
        indexes.add(table)
    checks = {}
    for table, check in connection.exec_driver_sql(
        # Every NOT NULL column also has a check with a generated name.
        "SELECT table_name, constraint_name FROM user_constraints WHERE constraint_type = 'C' "
        """AND (generated = 'USER NAME' OR NOT REGEXP_LIKE(search_condition_vc, '^"[^"]+" IS NOT NULL$'))"""
    ):
        checks.setdefault(table, set()).add(check)
    added_later = {'OAUTH_PROVIDER', 'EXTRA_OAUTH_PROVIDERS'}
    for table in metadata.tables.values():
        name = next((name for name in present if name.upper() == str(table.name).upper()), None)
        if name is None:
            continue
        expected = {str(column.name).upper() for column in table.columns}
        if name == 'GROUP_MEMBER':
            expected -= added_later
        if name in indexes or {column.upper() for column in columns[name]} != expected:
            return None
        # The baseline verification below compares the expressions of the expected checks.
        if checks.get(name, set()) != {
            str(check.name).upper() for check in table.constraints if isinstance(check, CheckConstraint) and check.name
        }:
            return None
    # owui_0001 creates no secondary indexes, unlike the ORM's create_all.
    missing = verify_oracle_schema(
        connection, metadata, allow_missing_indexes=True, allow_missing_unique=True, baseline=True, only=set(present)
    )
    tables = {name.upper() for name in present}
    expected = {
        str(i.name).upper() for t in metadata.tables.values() if str(t.name).upper() in tables for i in t.indexes
    }
    return set(present) if missing == expected else None


def _adopt(connection, metadata, head, frozen, resume):
    tables = _tables(connection)
    names = {name.lower() for name in tables}
    if 'alembic_version' in names:
        raise RuntimeError('Legacy Alembic history found. Review the existing schema before migrating.')
    if VERSION.upper() in tables:
        versions = connection.exec_driver_sql('SELECT version_num FROM owui_oracle_version').scalars().all()
        if versions:
            if versions == ['owui_0001']:
                # An adopted index may have another name. Compare definitions again after an interruption.
                return verify_oracle_schema(
                    connection, metadata, allow_missing_indexes=True, allow_missing_unique=True, baseline=True
                )
            if versions == ['owui_0002']:
                verify_oracle_schema(connection, metadata, baseline=True)
            return None
    for legacy in ('pinned_note', 'config_old', 'chatidtag', 'document'):
        if legacy in names:
            raise RuntimeError(f'Legacy table {legacy} found. Review its data before adopting the Oracle baseline.')
    if not names.intersection(t.name.lower() for t in metadata.tables.values()):
        return None
    if head != 'owui_0006':
        raise RuntimeError('Adopt an unversioned schema with the original Oracle baseline before upgrading')
    if VERSION.upper() in tables:
        present = _interrupted_tables(connection, metadata, frozen)
        if present:
            log.warning('Resuming owui_0001: %d of %d tables exist and are empty', len(present), len(frozen))
            resume.update(present)
            return None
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
        _check_version(guard)
        _check_owner(guard)
        _check_same_database(guard)
        _lock(guard)
        with engine.connect() as connection:
            _check_owner(connection)
            frozen = ScriptDirectory.from_config(context.config).get_revision('owui_0001').module.table_names()
            resume = set()
            missing = _adopt(connection, metadata, head, frozen, resume)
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
                resume_tables=resume,
                on_version_apply=check_head,
            )
            with context.begin_transaction():
                context.run_migrations()
            # The callback is not invoked for an already-current schema.
            check_head(heads=context.get_context().get_current_heads())
