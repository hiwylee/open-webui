"""Integration test for the Oracle 23ai vector store on a disposable local Oracle Free owner.

Set DATABASE_URL to the oracle+oracledb URL of an empty OWUI_TEST_* owner at 127.0.0.1 in FREEPDB1,
and PYTHONPATH=backend. The test creates document_chunk if needed and removes only its own collections.
"""

import json
import os
import tempfile
import time
from uuid import uuid4

from sqlalchemy.engine import make_url


def vector(i):
    return [float((i * 7 + k) % 11 + 1) for k in range(8)]


def main():
    run = uuid4().hex[:8]
    name = lambda suffix: f'{run}-{suffix}'  # noqa: E731

    def items(collection, count, text='본문', meta=None):
        return [
            {
                'id': f'{collection}-{i:05d}',
                'text': text,
                'vector': vector(i),
                'metadata': meta or {'file_id': 'odd' if i % 2 else 'even', 'n': i},
            }
            for i in range(count)
        ]

    client = Oracle23aiClient()
    collections = [name(s) for s in ('bulk', 'long', 'ops', 'perf')]
    try:
        bulk = collections[0]
        client.insert(bulk, items(bulk, 1500))
        assert len(client.get(bulk).ids[0]) == 1500
        assert len(client.query(bulk, {'file_id': 'odd'}).ids[0]) == 750
        assert len(client.query(bulk, {'file_id': 'odd'}, limit=5).ids[0]) == 5
        print('PASS get and query return every row; an explicit limit still applies')

        long = collections[1]
        text = '가나다라' * 12000  # 144 KB of UTF-8
        meta = {'file_id': 'big', 'desc': '설명' * 1500, 'n': 1, 'f': 1.5, 'b': True}  # over 4,000 bytes
        client.insert(long, [{'id': f'{long}-1', 'text': text, 'vector': vector(1), 'metadata': meta}])
        for result in (
            client.get(long),
            client.query(long, {'file_id': 'big'}),
            client.search(long, [vector(1)], limit=1),
        ):
            assert result.documents[0] == [text] and result.metadatas[0] == [meta], json.dumps(result.metadatas[0])[:80]
        print('PASS long text and metadata over 4,000 bytes round-trip through insert, get, query and search')

        ops = collections[2]
        client.insert(ops, items(ops, 6))
        client.upsert(
            ops,
            [
                {'id': f'{ops}-00000', 'text': 'first', 'vector': vector(0), 'metadata': {'file_id': 'even'}},
                {'id': f'{ops}-00000', 'text': 'last', 'vector': vector(0), 'metadata': {'file_id': 'even'}},
                {'id': f'{ops}-00009', 'text': 'new', 'vector': vector(9), 'metadata': {'file_id': 'odd'}},
            ],
        )
        got = client.get(ops)
        docs = dict(zip(got.ids[0], got.documents[0]))
        assert len(docs) == 7 and docs[f'{ops}-00000'] == 'last' and docs[f'{ops}-00009'] == 'new'
        client.delete(ops, ids=[])
        assert len(client.get(ops).ids[0]) == 7
        client.delete(ops, ids=[f'{ops}-00001', f'{ops}-00002', f'{ops}-00003'], filter={'file_id': 'odd'})
        assert sorted(client.get(ops).ids[0]) == [f'{ops}-{i:05d}' for i in (0, 2, 4, 5, 9)]
        found = client.search(ops, [vector(0)], filter={'file_id': {'$in': ['even']}}, limit=10)
        assert sorted(found.ids[0]) == [f'{ops}-{i:05d}' for i in (0, 2, 4)]
        for bad in ({"x') OR ('1": 'y'}, {'a.b': 'c'}):
            for call in (lambda: client.query(ops, bad), lambda: client.delete(ops, filter=bad)):
                try:
                    call()
                except ValueError:
                    pass
                else:
                    raise AssertionError('Unsafe filter key accepted')
        # A database error is raised, not reported as an empty result.
        try:
            client.search(ops, [[1.0, 2.0]], limit=1)  # 2 dimensions against stored 8
        except Exception as exc:
            assert 'ORA-' in str(exc), exc
        else:
            raise AssertionError('Database error reported as a result')
        assert client.query(ops, {'file_id': 'missing'}) is None
        assert len(client.get(ops).ids[0]) == 5
        assert client.has_collection(ops) and not client.has_collection(name('missing'))
        try:
            client.insert(ops, [items(ops, 1)[0], items(ops, 1)[0]])
        except Exception as exc:
            assert 'ORA-00001' in str(exc)
        else:
            raise AssertionError('Duplicate ID accepted')
        assert len(client.get(ops).ids[0]) == 5
        print(
            'PASS upsert, empty ID list, ID and filter delete, $in search, unsafe keys, raised DB errors, atomic insert'
        )

        perf = collections[3]
        timings = {}
        for step, call in (
            ('insert', lambda: client.insert(perf, items(perf, 5000, '텍스트 ' * 200))),
            ('upsert', lambda: client.upsert(perf, items(perf, 5000, 'u'))),
            ('delete', lambda: client.delete(perf, ids=[f'{perf}-{i:05d}' for i in range(5000)])),
        ):
            start = time.perf_counter()
            call()
            timings[step] = round(time.perf_counter() - start, 2)
        assert client.get(perf) is None
        print('PASS 5,000-row array DML', timings)
    finally:
        for collection in collections:
            client.delete_collection(collection)
        client.close()


if __name__ == '__main__':
    url = make_url(os.environ['DATABASE_URL'])
    if (
        url.drivername != 'oracle+oracledb'
        or url.host != '127.0.0.1'
        or not (url.username or '').upper().startswith('OWUI_TEST_')
        or url.query != {'service_name': 'FREEPDB1'}
    ):
        raise SystemExit('Use a dedicated local OWUI_TEST_* owner in FREEPDB1.')
    workdir = tempfile.TemporaryDirectory()
    os.environ.update(
        DATA_DIR=workdir.name,
        DATABASE_URL=f'sqlite:///{workdir.name}/webui.db',
        DATABASE_TYPE='sqlite',
        DATABASE_MIGRATION_URL='',
        DATABASE_HOST='',
        DATABASE_SCHEMA='',
        ENABLE_DB_MIGRATIONS='false',
        OFFLINE_MODE='true',
        VECTOR_DB='oracle23ai',
        ORACLE_DB_USE_WALLET='false',
        ORACLE_DB_USER=url.username,
        ORACLE_DB_PASSWORD=url.password,
        ORACLE_DB_DSN=f'{url.host}:{url.port or 1521}/{url.query["service_name"]}',
        ORACLE_VECTOR_LENGTH='8',
    )
    os.environ.pop('DATABASE_MIGRATION_URL')

    from open_webui.retrieval.vector.dbs.oracle23ai import Oracle23aiClient

    main()
