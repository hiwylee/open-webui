"""Read-only credential checks and SQLAlchemy parameter redaction regression checks."""

import asyncio
import os
import secrets
from unittest.mock import patch

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from open_webui.internal.oracle_compatibility import wallet_args


def check_pairs():
    common = dict(ORACLE_DB_USER='vector', ORACLE_DB_PASSWORD='v', ORACLE_DB_DSN='test', ORACLE_WALLET_DIR='/wallet')
    with patch.dict(os.environ, common, clear=True):
        args = wallet_args()
        assert (args['user'], args['password']) == ('vector', 'v')
        for name in ('DATABASE_USER', 'DATABASE_PASSWORD'):
            with patch.dict(os.environ, {name: 'partial'}):
                try:
                    wallet_args()
                except ValueError as exc:
                    assert 'partial' not in str(exc)
                else:
                    raise AssertionError('Mixed credential pair')
        with patch.dict(os.environ, DATABASE_USER='metadata', DATABASE_PASSWORD='m'):
            args = wallet_args()
            assert (args['user'], args['password']) == ('metadata', 'm')
    print('PASS shared, separate and rejected partial credential pairs')


async def check_errors():
    from open_webui.internal.db import async_engine, engine

    assert engine.hide_parameters and async_engine.sync_engine.hide_parameters
    marker = secrets.token_hex(32)
    # An invalid column produces a SQL error without creating or modifying any records.
    stmt = text('SELECT invalid_column FROM dual WHERE :secret IS NOT NULL')
    params = dict(secret=marker)
    try:
        with engine.connect() as conn:
            conn.execute(stmt, params)
    except DBAPIError as exc:
        assert marker not in str(exc) and 'hidden' in str(exc)
    else:
        raise AssertionError('Expected SQL error')
    try:
        async with async_engine.connect() as conn:
            await conn.execute(stmt, params)
    except DBAPIError as exc:
        assert marker not in str(exc) and 'hidden' in str(exc)
    else:
        raise AssertionError('Expected SQL error')
    await async_engine.dispose()
    engine.dispose()
    print('PASS bound parameters hidden from sync and async SQL errors')


if __name__ == '__main__':
    os.environ['ENABLE_DB_MIGRATIONS'] = 'false'
    check_pairs()
    asyncio.run(check_errors())
