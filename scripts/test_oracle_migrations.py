"""Integration smoke test. Requires an empty OWUI_TEST_* owner on a local Oracle Free instance.

Run with the backend environment. Set DATABASE_URL to a loopback oracle+oracledb
URL with an explicit service_name. Creates permanent test objects; never drops tables.
"""

import os
import tempfile
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import create_engine, make_url

BACKEND = Path(__file__).resolve().parents[1] / 'backend'
INI = 'open_webui/alembic-oracle.ini'


def main():
    url = make_url(os.environ['DATABASE_URL'])
    if (
        url.drivername != 'oracle+oracledb'
        or url.host != '127.0.0.1'
        or not (url.username or '').upper().startswith('OWUI_TEST_')
        or set(url.query) != {'service_name'}
        or url.query['service_name'].upper() != 'FREEPDB1'
    ):
        raise SystemExit('Use a dedicated local OWUI_TEST_* owner in FREEPDB1.')
    env = dict(
        os.environ,
        DATABASE_URL=os.environ['DATABASE_URL'],
        DATABASE_MIGRATION_URL=os.environ['DATABASE_URL'],
        DATABASE_TYPE='oracle+oracledb',
        DATABASE_HOST='',
        DATABASE_SCHEMA='',
        ORACLE_DB_USE_WALLET='false',
        ENABLE_DB_MIGRATIONS='true',
        OFFLINE_MODE='true',
        VECTOR_DB='chroma',
    )
    engine = create_engine(url)
    with engine.connect() as conn:
        if conn.exec_driver_sql('SELECT count(*) FROM user_tables').scalar_one():
            raise SystemExit('This test needs an empty owner.')

    def run(*command):
        subprocess.run([sys.executable, *command], cwd=BACKEND, env=env, check=True, timeout=180)

    run('-m', 'alembic', '-c', INI, 'upgrade', 'owui_0001')
    with engine.begin() as conn:
        assert conn.exec_driver_sql('SELECT version_num FROM owui_oracle_version').scalar_one() == 'owui_0001'
        conn.exec_driver_sql('CREATE INDEX chat_message_chat_parent_idx ON chat_message (chat_id, parent_id)')
        conn.exec_driver_sql("INSERT INTO config (key, value, updated_at) VALUES ('probe', 'true', 123)")

    with ThreadPoolExecutor(max_workers=2) as pool:
        workers = [pool.submit(run, '-c', 'import open_webui.config') for _ in range(2)]
        for worker in workers:
            worker.result()

    run('-c', 'import open_webui.config')
    with engine.connect() as conn:
        assert conn.exec_driver_sql('SELECT version_num FROM owui_oracle_version').scalar_one() == 'owui_0005'
        assert conn.exec_driver_sql("SELECT updated_at FROM config WHERE key='probe'").scalar_one() == 123
        assert conn.exec_driver_sql('SELECT count(*) FROM user_tables').scalar_one() == 62
    print('PASS Oracle phase recovery, concurrent startup, repeat startup and data preservation')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as workdir:
        os.environ.update(DATA_DIR=workdir, STATIC_DIR=os.path.join(workdir, 'static'))
        main()
