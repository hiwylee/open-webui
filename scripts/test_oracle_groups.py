"""Run in an isolated OWUI_GROUPCHECK schema after upgrading to head."""

import asyncio
import uuid

from sqlalchemy import text


async def check():
    async with get_async_db() as session:
        if (
            session.bind.dialect.name != 'oracle'
            or (await session.scalar(text('SELECT USER FROM dual'))) != 'OWUI_GROUPCHECK'
        ):
            raise RuntimeError('Requires isolated OWUI_GROUPCHECK')
    uid = str(uuid.uuid4())

    async def create(suffix, parent=None):
        return await Groups.insert_new_group(
            uid, GroupForm(name=uid + suffix, description='test', parent_group_id=parent)
        )

    a, b = await create('a'), await create('b')
    child, sibling = await create('1', a.id), await create('2', a.id)
    await Groups.sync_groups_by_group_names(uid, [child.name, sibling.name, b.name])

    async def membership(session=None):
        groups = await Groups.get_groups_by_member_id(uid, db=session, include_inherited=True)
        assert len(groups) == len({g.id for g in groups})
        return {g.id for g in groups}

    async with get_async_db() as session:
        await session.begin()
        assert await membership(session) == {child.id, sibling.id, a.id, b.id}
        await Groups.remove_users_from_group(child.id, [uid])
        assert await membership(session) == {sibling.id, a.id, b.id}
        await Groups.remove_users_from_group(sibling.id, [uid])
        assert await membership(session) == await membership() == {b.id}
    await Groups.sync_groups_by_group_names(uid, [])
    assert await membership() == set()
    print('PASS membership, sync, multiple inheritance paths, old and new session revocation')

    async def move(group, parent):
        form = GroupUpdateForm(name=group.name, description='test', parent_group_id=parent.id)
        return await Groups.update_group_by_id(group.id, form)

    try:
        async with hierarchy_transaction():
            first = asyncio.create_task(move(a, b))
            second = asyncio.create_task(move(b, a))
            await asyncio.sleep(0.5)
            assert not first.done() and not second.done()
            raise ValueError('force rollback')
    except ValueError:
        pass
    results = await asyncio.gather(first, second, return_exceptions=True)
    assert sum(isinstance(r, GroupHierarchyError) for r in results) == 1, results
    assert sum(not isinstance(r, Exception) for r in results) == 1, results
    for g in [child, sibling, a, b]:
        assert await Groups.delete_group_by_id(g.id)
    print('PASS group CRUD, rollback, mutually exclusive parent changes')

    x = await Teams.insert_new_team(uid, TeamForm(name=uid + 'x'))
    y = await Teams.insert_new_team(uid, TeamForm(name=uid + 'y'))
    results = await asyncio.gather(
        Teams.update_team_by_id(x.id, TeamForm(name=x.name, parent_id=y.id)),
        Teams.update_team_by_id(y.id, TeamForm(name=y.name, parent_id=x.id)),
        return_exceptions=True,
    )
    assert sum(isinstance(r, TeamMembershipError) for r in results) == 1, results
    assert sum(not isinstance(r, Exception) for r in results) == 1, results
    for team in (x, y) if isinstance(results[1], TeamMembershipError) else (y, x):
        assert await Teams.delete_team_by_id(team.id)
    print('PASS team CRUD and cycle prevention')


async def main():
    try:
        await check()
    finally:
        await async_engine.dispose()


if __name__ == '__main__':
    import os
    from sqlalchemy import make_url

    url = make_url(os.environ['DATABASE_URL'])
    if (
        url.drivername != 'oracle+oracledb'
        or url.host != '127.0.0.1'
        or url.username != 'OWUI_GROUPCHECK'
        or url.query != {'service_name': 'FREEPDB1'}
    ):
        raise SystemExit('Requires isolated OWUI_GROUPCHECK on local Oracle Free.')
    os.environ.update(
        DATABASE_HOST='',
        DATABASE_SCHEMA='',
        ORACLE_DB_USE_WALLET='false',
        ENABLE_DB_MIGRATIONS='false',
        OFFLINE_MODE='true',
        DATABASE_TYPE=url.drivername,
    )

    from open_webui.internal.db import async_engine, get_async_db
    from open_webui.models.groups import Groups, GroupForm, GroupHierarchyError, GroupUpdateForm, hierarchy_transaction
    from open_webui.models.teams import Teams, TeamForm, TeamMembershipError

    asyncio.run(main())
