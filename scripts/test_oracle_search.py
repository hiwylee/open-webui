"""Exercise both knowledge searches and chat visibility on isolated test data."""

import asyncio
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import select, text


async def check(db):
    uid = uuid4().hex
    kid = uuid4().hex
    db.add(Knowledge(id=kid, user_id=uid, name='test', description='probe', created_at=1, updated_at=1))
    marker = '문서' + uid
    matching = set()
    data = [{'content': marker + 'x' * (n - len(marker.encode()))} for n in (3999, 4000, 4001)] + [
        {'content': marker + '한' * 30000},
        {'content': '한' * 2000 + marker},
        {'content': None},
        {},
    ]
    await db.flush()
    for record in data:
        fid = uuid4().hex
        if record.get('content'):
            matching.add(fid)
            if not record['content'].startswith(marker):
                late = fid
        db.add(File(id=fid, user_id=uid, filename='probe.txt', data=record, created_at=1, updated_at=1))
        await db.flush()
        db.add(KnowledgeFile(id=uuid4().hex, user_id=uid, knowledge_id=kid, file_id=fid, created_at=1, updated_at=1))
    await db.flush()
    options = dict(user_id=uid, query=marker.upper(), include_content=True)
    for cap in [100000, len(marker)]:
        with patch('open_webui.models.knowledge.FILE_CONTENT_SEARCH_MAX_CHARS', cap):
            for response in (
                await Knowledges.search_knowledge_files(options, db=db),
                await Knowledges.search_files_by_id(kid, uid, options, db=db),
            ):
                expected = matching if cap == 100000 else matching - {late}
                assert {i.id for i in response.items} == expected and response.total == len(expected), response.total
        print('PASS knowledge search both paths', cap, len(expected))

    rows = [{'internal': True}, {'internal': False}, {'internal': 'true'}, {'internal': None}, {}]
    ids = [uuid4().hex for _ in rows]
    db.add_all(Chat(id=key, user_id=uid, chat={}, meta=row) for key, row in zip(ids, rows))
    await db.flush()
    flag = Chat.meta['internal'].as_boolean()
    for predicate, expected in [(flag.is_(True), ids[:1]), (flag.is_not(True), ids[1:]), (flag.is_(False), ids[1:2])]:
        actual = set((await db.scalars(select(Chat.id).where(Chat.user_id == uid, predicate))).all())
        assert actual == set(expected), [ids.index(key) for key in actual]
    print('PASS chat JSON true, false, string true, null and missing')


async def main():
    try:
        async with get_async_db() as db:
            if db.bind.dialect.name == 'oracle':
                if await db.scalar(text('SELECT USER FROM dual')) != 'OWUI_CONTENTCHECK':
                    raise RuntimeError('Requires OWUI_CONTENTCHECK')
            elif db.bind.dialect.name != 'sqlite':
                raise RuntimeError('Use an isolated SQLite or Oracle schema')
            try:
                await check(db)
            finally:
                await db.rollback()
    finally:
        await async_engine.dispose()


if __name__ == '__main__':
    import os
    from sqlalchemy import make_url

    url = make_url(os.environ['DATABASE_URL'])
    if (
        url.drivername != 'oracle+oracledb'
        or url.host != '127.0.0.1'
        or url.username != 'OWUI_CONTENTCHECK'
        or url.query != {'service_name': 'FREEPDB1'}
    ) and url.drivername != 'sqlite':
        raise SystemExit('Requires isolated OWUI_CONTENTCHECK on local Oracle Free.')
    os.environ.update(
        DATABASE_HOST='',
        DATABASE_SCHEMA='',
        ORACLE_DB_USE_WALLET='false',
        ENABLE_DB_MIGRATIONS='false',
        OFFLINE_MODE='true',
        DATABASE_TYPE=url.drivername,
    )

    from open_webui.internal.db import async_engine, get_async_db
    from open_webui.models.chats import Chat
    from open_webui.models.files import File
    from open_webui.models.knowledge import Knowledge, KnowledgeFile, Knowledges

    asyncio.run(main())
