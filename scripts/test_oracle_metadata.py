"""Run after test_oracle_migrations.py in a disposable local Oracle Free owner."""

import asyncio
import os
import tempfile
from uuid import uuid4

from sqlalchemy import make_url, select, text


async def check_team_move():
    """Run only inside an isolated test database with migrations applied."""
    from open_webui.internal.db import get_async_db
    from open_webui.models.teams import (
        Team,
        TeamForm,
        TeamMember,
        TeamMembershipError,
        Teams,
        User,
        active_owners,
    )

    parent, child, uid = (uuid4().hex for _ in range(3))
    times = dict(created_at=1, updated_at=1)
    async with get_async_db() as db:
        db.add(User(id=uid, name=uid, role='user'))
        db.add(Team(id=parent, user_id=uid, name='parent', **times))
        await db.flush()
        db.add(Team(id=child, user_id=uid, name='child', parent_id=parent, **times))
        await db.flush()
        for tid in (parent, child):
            db.add(TeamMember(id=uuid4().hex, team_id=tid, user_id=uid, role='owner', **times))
        await db.commit()

    results = await asyncio.gather(
        Teams.update_team_by_id(child, TeamForm(name='child', parent_id=None)),
        Teams.set_member_role(child, [uid], 'member'),
        return_exceptions=True,
    )
    for result in results:
        if isinstance(result, BaseException) and not isinstance(result, TeamMembershipError):
            raise result
    assert sum(isinstance(r, TeamMembershipError) for r in results) == 1
    async with get_async_db() as db:
        team = await db.get(Team, child)
        owners = (await db.execute(active_owners([child]))).all()
        assert (team.parent_id is None and len(owners) == 1) or (team.parent_id == parent and not owners)
        print('PASS competing team move and demotion on', db.bind.dialect.name)


async def main():
    url = make_url(os.environ['DATABASE_URL'])
    if (
        url.drivername != 'oracle+oracledb'
        or url.host != '127.0.0.1'
        or not (url.username or '').upper().startswith('OWUI_TEST_')
        or url.query != {'service_name': 'FREEPDB1'}
    ):
        raise SystemExit('Use a local OWUI_TEST_* schema in FREEPDB1')
    os.environ.update(
        DATABASE_TYPE='oracle+oracledb',
        DATABASE_HOST='',
        DATABASE_SCHEMA='',
        ORACLE_DB_USE_WALLET='false',
        ENABLE_DB_MIGRATIONS='false',
        VECTOR_DB='chroma',
    )
    from open_webui.internal.db import get_async_db, text_equals, text_sort_key
    from open_webui.models.channels import ChannelWebhook
    from open_webui.models.chats import Chat, Chats
    from open_webui.models.config import Config
    from open_webui.models.groups import Group, GroupMember, GroupModel, Groups, lock_oracle_hierarchy
    from open_webui.models.notes import Note
    from open_webui.models.tasks import Task, Tasks, priority_rank
    from open_webui.models.teams import Team, TeamMember, TeamMembershipError, Teams, User, active_owners

    key = uuid4().hex
    ids = [key + 'a', key + 'b']
    token = 'x' * 5000
    times = dict(created_at=1, updated_at=1)
    async with get_async_db() as db:
        identity = (
            await db.execute(
                text(
                    "SELECT USER, SYS_CONTEXT('USERENV','CURRENT_SCHEMA'), SYS_CONTEXT('USERENV','CON_NAME') FROM dual"
                )
            )
        ).one()
        if tuple(identity) != (url.username.upper(), url.username.upper(), 'FREEPDB1'):
            raise RuntimeError('Unexpected test target')
        print((await db.execute(text('SELECT banner FROM v$version'))).scalar())
        db.add(ChannelWebhook(id=key, channel_id=key, user_id=key, name='probe', token=token, **times))
        db.add(Group(id=key, user_id=key, name='그룹' + key, description='', **times))
        db.add(Team(id=key, user_id=ids[0], name='probe', **times))
        await db.flush()
        for uid in ids:
            db.add(User(id=uid, name=uid, role='user'))
            db.add(TeamMember(id=uid, user_id=uid, team_id=key, role='owner', **times))
            title = 'Alpha' if uid == ids[1] else 'zulu'
            for archived in (False, True):
                db.add(Chat(id=uid + str(archived), user_id=key, title=title, archived=archived, meta={}, **times))
            db.add(
                Task(
                    id=uid,
                    folder_id=key,
                    number=ids.index(uid),
                    user_id=uid,
                    title=title,
                    due_date='2026-01-01' if uid == ids[1] else None,
                    status='open',
                    priority='urgent' if uid == ids[1] else 'low',
                    status_at=1,
                    **times,
                )
            )
            db.add(Note(id=uid, title='한' * 2000 + uid))
        await db.commit()

    async with get_async_db() as db:
        assert GroupModel.model_validate(await db.get(Group, key)).description == ''
        for value, expected in [(token, key), (token[:-1] + 'z', None)]:
            stmt = select(ChannelWebhook.id).where(ChannelWebhook.id == key, text_equals(ChannelWebhook.token, value))
            assert (await db.scalar(stmt)) == expected
        stmt = select(Task.id).where(Task.id.in_(ids)).order_by(priority_rank())
        assert list(await db.scalars(stmt)) == ids[::-1]
        stmt = select(Note.id).where(Note.id.in_(ids)).order_by(text_sort_key(Note.title), Note.id)
        assert [await db.scalar(stmt.offset(i).limit(1)) for i in range(2)] == ids

    def blocked(name):
        return False

    assert await Groups.sync_oauth_memberships(ids[0], 'provider', ['그룹' + key], blocked) == (set(), {key}, True)
    assert await Groups.sync_oauth_memberships(ids[0], 'other', ['그룹' + key], blocked) == (set(), set(), True)
    assert await Groups.sync_oauth_memberships(ids[0], 'other', None, blocked) == (set(), set(), False)
    assert await Groups.sync_oauth_memberships(ids[0], 'other', [], blocked) == (set(), set(), True)
    assert await Groups.sync_oauth_memberships(ids[0], 'provider', None, blocked) == (set(), set(), False)
    async with get_async_db() as db:
        grant = select(GroupMember.oauth_provider).where(GroupMember.user_id == ids[0], GroupMember.group_id == key)
        assert await db.scalar(grant) == 'provider'
    assert await Groups.sync_oauth_memberships(ids[0], 'provider', [], blocked) == ({key}, set(), True)
    async with get_async_db() as db:
        assert (await db.execute(grant)).first() is None

    active = await Chats.get_chat_title_id_list_by_user_id(key, sort_by='title', sort_dir='asc')
    archived = await Chats.get_archived_chat_list_by_user_id(key, {'order_by': 'title', 'direction': 'desc'})
    assert [chat.title for chat in active] == ['Alpha', 'zulu']
    assert [chat.title for chat in archived] == ['zulu', 'Alpha']
    for sort in ('title', 'due_date', 'priority'):
        result = await Tasks.get_tasks([key], sort_by=sort, sort_dir='desc' if sort == 'priority' else 'asc')
        assert [task.id for task in result['tasks']] == ids[::-1]
    result = await Tasks.get_tasks([key], priorities=['urgent', 'none'])
    assert result['total'] == 1 and result['tasks'][0].id == ids[1]

    async with get_async_db() as first, get_async_db() as second:
        await lock_oracle_hierarchy(first, Group)
        await second.connection()
        waiting = asyncio.create_task(lock_oracle_hierarchy(second, Group))
        await asyncio.sleep(0.2)
        assert not waiting.done()
        await first.rollback()
        await asyncio.wait_for(waiting, 5)
        await second.rollback()

    async with get_async_db() as db:
        # Config.get also returns runtime defaults even when the database has no row.
        if await db.get(Config, 'user.permissions.chat.edit') is not None:
            raise RuntimeError('Expected a disposable owner without flattened permission settings')
        settings = await db.get(Config, 'user.permissions')
        if settings is not None and settings.value != {'chat': {'keep': True, 'edit': False}}:
            raise RuntimeError('Unexpected existing permission settings')
    await Config.upsert({'user.permissions': {'chat': {'keep': True}}, 'user.permissions.chat.edit': False})
    await Config.repair_config_rows()
    assert await Config.get('user.permissions') == {'chat': {'keep': True, 'edit': False}}
    results = await asyncio.gather(
        Teams.remove_members(key, [ids[0]]), Teams.set_member_role(key, [ids[1]], 'member'), return_exceptions=True
    )
    for result in results:
        if isinstance(result, BaseException) and not isinstance(result, TeamMembershipError):
            raise result
    assert sum(isinstance(r, TeamMembershipError) for r in results) == 1
    async with get_async_db() as db:
        assert len((await db.execute(active_owners([key]))).all()) == 1
    await check_team_move()
    print('PASS Oracle CLOB, group, config and competing team owner updates')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as workdir:
        os.environ.update(DATA_DIR=workdir, STATIC_DIR=os.path.join(workdir, 'static'))
        asyncio.run(main())
