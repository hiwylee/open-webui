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
CRASH = """
import os
from sqlalchemy import Engine, event

seen = 0

@event.listens_for(Engine, 'before_cursor_execute')
def crash(conn, cursor, statement, parameters, context, executemany):
    global seen
    if statement.startswith('CREATE TABLE ') and 'owui_oracle' not in statement:
        if seen == {count}:
            os._exit(9)
        seen += 1

import open_webui.config
"""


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

    # Each table commits on its own. Kill two attempts inside owui_0001, then resume.
    for count, total in ((10, 10), (25, 35)):
        code = CRASH.format(count=count)
        assert subprocess.run([sys.executable, '-c', code], cwd=BACKEND, env=env, timeout=180).returncode == 9
        with engine.connect() as conn:
            # The lock and version tables come first.
            assert conn.exec_driver_sql('SELECT count(*) FROM user_tables').scalar_one() == total + 2
            assert conn.exec_driver_sql('SELECT count(*) FROM owui_oracle_version').scalar_one() == 0

    # Data means that the tables are not leftovers of this migration.
    insert = "INSERT INTO access_grant VALUES ('probe', 'a', 'b', 'c', 'd', 'e', 1)"
    with engine.begin() as conn:
        conn.exec_driver_sql(insert)
    refused = subprocess.run(
        [sys.executable, '-m', 'alembic', '-c', INI, 'upgrade', 'head'],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert refused.returncode and 'is incompatible' in refused.stderr
    with engine.begin() as conn:
        assert conn.exec_driver_sql('SELECT count(*) FROM user_tables').scalar_one() == 37
        conn.exec_driver_sql("DELETE FROM access_grant WHERE id = 'probe'")

    # Neither are tables that somebody altered.
    for change, undo in (
        ('ADD (note CLOB)', 'DROP (note)'),
        ("ADD CONSTRAINT ck_probe CHECK (permission <> 'x')", 'DROP CONSTRAINT ck_probe'),
        ("ADD CHECK (permission <> 'x')", None),
    ):
        with engine.begin() as conn:
            conn.exec_driver_sql(f'ALTER TABLE access_grant {change}')
        refused = subprocess.run(
            [sys.executable, '-m', 'alembic', '-c', INI, 'upgrade', 'head'],
            cwd=BACKEND,
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert refused.returncode and 'is incompatible' in refused.stderr
        with engine.begin() as conn:
            if undo is None:
                name = conn.exec_driver_sql(
                    "SELECT constraint_name FROM user_constraints WHERE table_name = 'ACCESS_GRANT' "
                    "AND search_condition_vc LIKE 'permission%'"
                ).scalar_one()
                undo = f'DROP CONSTRAINT {name}'
            conn.exec_driver_sql(f'ALTER TABLE access_grant {undo}')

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
        assert conn.exec_driver_sql('SELECT version_num FROM owui_oracle_version').scalar_one() == 'owui_0006'
        assert conn.exec_driver_sql("SELECT updated_at FROM config WHERE key='probe'").scalar_one() == 123
        assert conn.exec_driver_sql('SELECT count(*) FROM user_tables').scalar_one() == 62
    print('PASS Oracle phase recovery, concurrent startup, repeat startup and data preservation')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as workdir:
        os.environ.update(DATA_DIR=workdir, STATIC_DIR=os.path.join(workdir, 'static'))
        main()
