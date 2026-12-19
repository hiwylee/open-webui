"""Integration test for a disposable, migrated OWUI_LOCKCHECK schema on local Oracle Free.

Checks that concurrent claims skip rows another worker holds (FOR UPDATE STOPKEY) and that
the ORA-02014 fallback never returns the same row twice. With EXECUTE on DBMS_LOCK, a hierarchy lock serializes hierarchy changes without
blocking other row updates on the table.
"""

import asyncio
from uuid import uuid4

from sqlalchemy import delete, select, text, update


async def claim_pair(owner, limit):
    """Two workers: the first holds its claim open while the second claims."""
    due = [Chat.user_id == owner, Chat.timer_at <= 10**18]
    async with AsyncSessionLocal() as first, AsyncSessionLocal() as second:
        held = [row.id for row in await db_module.claim_rows(first, Chat, due, Chat.timer_at, limit)]
        other = [row.id for row in await db_module.claim_rows(second, Chat, due, Chat.timer_at, limit)]
        await second.rollback()
        await first.rollback()
    return held, other


async def main():
    async with AsyncSessionLocal() as db:
        if Chat.__table__.schema or await db.scalar(text('select user from dual')) != 'OWUI_LOCKCHECK':
            raise RuntimeError('Unexpected lock test owner')
    owner = str(uuid4())
    ids = [f'{owner}-{i:02d}' for i in range(10)]
    team_ids = []
    try:
        async with AsyncSessionLocal() as db:
            db.add_all(
                [
                    Chat(id=cid, user_id=owner, title='t', chat={}, meta={}, timer_at=i, created_at=0, updated_at=0)
                    for i, cid in enumerate(ids)
                ]
            )
            await db.commit()
        held, other = await claim_pair(owner, 3)
        assert (held, other) == (ids[:3], ids[3:6]), (held, other)
        # The ORA-02014 fallback never hands out a row twice, but locked candidates use up its limit.
        db_module._oracle_limited_row_locks = False
        held, other = await claim_pair(owner, 3)
        assert held == ids[:3] and not set(held) & set(other), (held, other)
        db_module._oracle_limited_row_locks = True
        print('PASS claims skip rows locked by another worker; fallback claims stay disjoint')

        async with AsyncSessionLocal() as db:
            granted = bool(
                await db.scalar(
                    text("select count(*) from user_tab_privs where table_name = 'DBMS_LOCK' and privilege = 'EXECUTE'")
                )
            )
        x = await Teams.insert_new_team(owner, TeamForm(name=owner + 'x'))
        team_ids.append(x.id)
        async with AsyncSessionLocal() as holder, AsyncSessionLocal() as writer, AsyncSessionLocal() as rival:
            await lock_oracle_hierarchy(holder, Team)
            # A second hierarchy change waits for the first.
            waiting = asyncio.create_task(lock_oracle_hierarchy(rival, Team))
            await asyncio.sleep(1)
            assert not waiting.done()
            if granted:
                # Other row updates on the team table carry on.
                await asyncio.wait_for(
                    writer.execute(update(Team).where(Team.id == x.id).values(updated_at=Team.updated_at)), 5
                )
                await writer.commit()
            await holder.rollback()
            await asyncio.wait_for(waiting, 15)
            await rival.rollback()
        print(
            'PASS hierarchy lock serializes changes'
            + (' and leaves row updates alone (DBMS_LOCK)' if granted else ' (table lock without DBMS_LOCK)')
        )
    finally:
        db_module._oracle_limited_row_locks = True
        async with AsyncSessionLocal() as db:
            await db.execute(delete(Chat).where(Chat.user_id == owner))
            await db.commit()
        for team_id in team_ids:
            await Teams.delete_team_by_id(team_id)
        await async_engine.dispose()


if __name__ == '__main__':
    import os
    from sqlalchemy import make_url

    url = make_url(os.environ['DATABASE_URL'])
    if (
        url.drivername != 'oracle+oracledb'
        or url.host != '127.0.0.1'
        or url.username != 'OWUI_LOCKCHECK'
        or url.query != {'service_name': 'FREEPDB1'}
    ):
        raise SystemExit('Requires isolated OWUI_LOCKCHECK on local Oracle Free.')
    os.environ.update(
        DATABASE_HOST='',
        DATABASE_SCHEMA='',
        ORACLE_DB_USE_WALLET='false',
        ENABLE_DB_MIGRATIONS='false',
        OFFLINE_MODE='true',
        DATABASE_TYPE=url.drivername,
    )

    import open_webui.internal.db as db_module
    from open_webui.internal.db import AsyncSessionLocal, async_engine
    from open_webui.models.chats import Chat
    from open_webui.models.groups import lock_oracle_hierarchy
    from open_webui.models.teams import Team, TeamForm, Teams

    asyncio.run(main())
