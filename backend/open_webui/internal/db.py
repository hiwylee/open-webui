import os
import json
import logging
from contextlib import contextmanager
from typing import Any, Optional

from open_webui.internal.wrappers import register_connection
from open_webui.env import (
    OPEN_WEBUI_DIR,
    DATABASE_URL,
    DATABASE_SCHEMA,
    DATABASE_POOL_MAX_OVERFLOW,
    DATABASE_POOL_RECYCLE,
    DATABASE_POOL_SIZE,
    DATABASE_POOL_TIMEOUT,
    DATABASE_ENABLE_SQLITE_WAL,
    DATABASE_ENABLE_SESSION_SHARING,
    ENABLE_DB_MIGRATIONS,
    DATABASE_TYPE,
)
from peewee_migrate import Router
from sqlalchemy import Dialect, create_engine, MetaData, event, types
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import scoped_session, sessionmaker, Session
from sqlalchemy.pool import QueuePool, NullPool
from sqlalchemy.sql.type_api import _T
from typing_extensions import Self

log = logging.getLogger(__name__)


class JSONField(types.TypeDecorator):
    impl = types.Text
    cache_ok = True

    def process_bind_param(self, value: Optional[_T], dialect: Dialect) -> Any:
        return json.dumps(value)

    def process_result_value(self, value: Optional[_T], dialect: Dialect) -> Any:
        if value is not None:
            return json.loads(value)

    def copy(self, **kw: Any) -> Self:
        return JSONField(self.impl.length)

    def db_value(self, value):
        return json.dumps(value)

    def python_value(self, value):
        if value is not None:
            return json.loads(value)


# Workaround to handle the peewee migration
# This is required to ensure the peewee migration is handled before the alembic migration
def handle_peewee_migration(DATABASE_URL):
    # db = None
    try:
        # Replace the postgresql:// with postgres:// to handle the peewee migration
        db = register_connection(DATABASE_URL.replace("postgresql://", "postgres://"))
        migrate_dir = OPEN_WEBUI_DIR / "internal" / "migrations"
        router = Router(db, logger=log, migrate_dir=migrate_dir)
        router.run()
        db.close()

    except Exception as e:
        log.error(f"Failed to initialize the database connection: {e}")
        log.warning(
            "Hint: If your database password contains special characters, you may need to URL-encode it."
        )
        raise
    finally:
        # Properly closing the database connection
        if db and not db.is_closed():
            db.close()

        # Assert if db connection has been closed
        assert db.is_closed(), "Database connection is still open."


if ENABLE_DB_MIGRATIONS:
    handle_peewee_migration(DATABASE_URL)


SQLALCHEMY_DATABASE_URL = DATABASE_URL

# Handle Oracle with Wallet (Autonomous Database)
if DATABASE_TYPE and "oracle" in DATABASE_TYPE.lower():
    oracle_use_wallet = os.environ.get("ORACLE_DB_USE_WALLET", "").lower() == "true"

    if oracle_use_wallet:
        log.info("Configuring Oracle connection with wallet for Metadata DB")

        oracle_user = os.environ.get("DATABASE_USER") or os.environ.get("ORACLE_DB_USER")
        oracle_password = os.environ.get("DATABASE_PASSWORD") or os.environ.get("ORACLE_DB_PASSWORD")
        oracle_dsn = os.environ.get("ORACLE_DB_DSN", "")
        oracle_wallet_dir = os.environ.get("ORACLE_WALLET_DIR", "")
        oracle_wallet_password = os.environ.get("ORACLE_WALLET_PASSWORD", "")

        if not all([oracle_user, oracle_password, oracle_dsn, oracle_wallet_dir]):
            raise ValueError(
                "Oracle Wallet configuration incomplete. Required: "
                "DATABASE_USER (or ORACLE_DB_USER), DATABASE_PASSWORD (or ORACLE_DB_PASSWORD), "
                "ORACLE_DB_DSN, ORACLE_WALLET_DIR"
            )

        # Create Oracle connection with wallet
        def create_oracle_connection():
            import oracledb

            conn = oracledb.connect(
                user=oracle_user,
                password=oracle_password,
                dsn=oracle_dsn,
                config_dir=oracle_wallet_dir,
                wallet_location=oracle_wallet_dir,
                wallet_password=oracle_wallet_password if oracle_wallet_password else None,
            )
            return conn

        # Use connection creator for Oracle with wallet
        engine_params = {
            "creator": create_oracle_connection,
            "pool_pre_ping": True,
        }

        if isinstance(DATABASE_POOL_SIZE, int) and DATABASE_POOL_SIZE > 0:
            engine_params.update({
                "pool_size": DATABASE_POOL_SIZE,
                "max_overflow": DATABASE_POOL_MAX_OVERFLOW,
                "pool_timeout": DATABASE_POOL_TIMEOUT,
                "pool_recycle": DATABASE_POOL_RECYCLE,
                "poolclass": QueuePool,
            })

        # Use a dummy URL since we're using creator
        engine = create_engine("oracle+oracledb://", **engine_params)

        log.info(f"Oracle Metadata DB configured: user={oracle_user}, dsn={oracle_dsn}")

        # Apply Oracle type compiler patching (step 1 - doesn't need Base)
        try:
            from open_webui.internal.oracle_compatibility import patch_oracle_type_compiler
            patch_oracle_type_compiler()
            log.info("✓ Oracle type compiler patched")
        except Exception as e:
            log.warning(f"Failed to patch Oracle type compiler: {e}")
    else:
        log.info("Oracle connection without wallet - using standard DATABASE_URL")
        # Fall through to standard connection handling below

# Handle SQLCipher URLs
elif SQLALCHEMY_DATABASE_URL.startswith("sqlite+sqlcipher://"):
    database_password = os.environ.get("DATABASE_PASSWORD")
    if not database_password or database_password.strip() == "":
        raise ValueError(
            "DATABASE_PASSWORD is required when using sqlite+sqlcipher:// URLs"
        )

    # Extract database path from SQLCipher URL
    db_path = SQLALCHEMY_DATABASE_URL.replace("sqlite+sqlcipher://", "")

    # Create a custom creator function that uses sqlcipher3
    def create_sqlcipher_connection():
        import sqlcipher3

        conn = sqlcipher3.connect(db_path, check_same_thread=False)
        conn.execute(f"PRAGMA key = '{database_password}'")
        return conn

    engine = create_engine(
        "sqlite://",  # Dummy URL since we're using creator
        creator=create_sqlcipher_connection,
        echo=False,
    )

    log.info("Connected to encrypted SQLite database using SQLCipher")

elif "sqlite" in SQLALCHEMY_DATABASE_URL:
    engine = create_engine(
        SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
    )

    def on_connect(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        if DATABASE_ENABLE_SQLITE_WAL:
            cursor.execute("PRAGMA journal_mode=WAL")
        else:
            cursor.execute("PRAGMA journal_mode=DELETE")
        cursor.close()

    event.listen(engine, "connect", on_connect)

# For other databases (PostgreSQL, MySQL, Oracle without wallet, etc.)
if 'engine' not in locals():
    if isinstance(DATABASE_POOL_SIZE, int):
        if DATABASE_POOL_SIZE > 0:
            engine = create_engine(
                SQLALCHEMY_DATABASE_URL,
                pool_size=DATABASE_POOL_SIZE,
                max_overflow=DATABASE_POOL_MAX_OVERFLOW,
                pool_timeout=DATABASE_POOL_TIMEOUT,
                pool_recycle=DATABASE_POOL_RECYCLE,
                pool_pre_ping=True,
                poolclass=QueuePool,
            )
        else:
            engine = create_engine(
                SQLALCHEMY_DATABASE_URL, pool_pre_ping=True, poolclass=NullPool
            )
    else:
        engine = create_engine(SQLALCHEMY_DATABASE_URL, pool_pre_ping=True)


SessionLocal = sessionmaker(
    autocommit=False, autoflush=False, bind=engine, expire_on_commit=False
)
metadata_obj = MetaData(schema=DATABASE_SCHEMA)
Base = declarative_base(metadata=metadata_obj)
ScopedSession = scoped_session(SessionLocal)

# Apply Oracle metadata fixes after Base is defined (step 2)
# Note: This will only fix tables that have been imported so far
# For complete coverage, call fix_metadata_for_oracle() again after all models are imported
if DATABASE_TYPE and "oracle" in DATABASE_TYPE.lower():
    try:
        from open_webui.internal.oracle_compatibility import fix_metadata_for_oracle
        fixed = fix_metadata_for_oracle(Base.metadata)
        if fixed > 0:
            log.info(f"✓ Oracle metadata fixed: {fixed} columns")
        else:
            log.debug("No columns to fix at this stage (models not yet imported)")
    except Exception as e:
        log.warning(f"Failed to fix Oracle metadata: {e}")


def get_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


get_db = contextmanager(get_session)


@contextmanager
def get_db_context(db: Optional[Session] = None):
    if isinstance(db, Session) and DATABASE_ENABLE_SESSION_SHARING:
        yield db
    else:
        with get_db() as session:
            yield session
