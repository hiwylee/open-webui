"""Run the same model and router checks on SQLite, PostgreSQL or Oracle.

Use a disposable database at the migration head. Set DATABASE_URL, WEBUI_SECRET_KEY
and PYTHONPATH=backend. Fixtures use fresh IDs and stay in the database.
"""

import asyncio
import os
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

from sqlalchemy.engine import make_url

if __name__ == '__main__':
    url = make_url(os.environ['DATABASE_URL'])
    name = (url.username or '').upper() if url.get_backend_name() == 'oracle' else (url.database or '').upper()
    if url.get_backend_name() != 'sqlite' and (url.host != '127.0.0.1' or not name.startswith('OWUI_TEST')):
        raise SystemExit('Use a disposable local OWUI_TEST* schema or database.')
    workdir = tempfile.TemporaryDirectory()
    os.environ.update(
        DATA_DIR=workdir.name,
        STATIC_DIR=os.path.join(workdir.name, 'static'),
        DATABASE_HOST='',
        DATABASE_SCHEMA='',
        DATABASE_TYPE=url.drivername,
        DATABASE_MIGRATION_URL=os.environ['DATABASE_URL'],
        ORACLE_DB_USE_WALLET='false',
        VECTOR_DB='chroma',
        ENABLE_DB_MIGRATIONS='true' if url.get_backend_name() != 'oracle' else 'false',
        OFFLINE_MODE='true',
    )

    import open_webui.main as main
    from open_webui.internal.db import engine, get_async_db
    from open_webui.models.access_grants import AccessGrant
    from open_webui.models.analytics_sessions import list_sessions, message_events, session_messages, session_trace
    from open_webui.models.automations import Automation, Automations
    from open_webui.models.calendar import Calendar, Calendars
    from open_webui.models.canvases import Canvas, Canvases
    from open_webui.models.channels import ChannelMember, Channels, CreateChannelForm
    from open_webui.models.chat_messages import ChatMessage, ChatMessages
    from open_webui.models.chats import Chat, Chats
    from open_webui.models.comments import Comment
    from open_webui.models.config import Config
    from open_webui.models.files import File, Files
    from open_webui.models.folders import Folder
    from open_webui.models.memories import Memories
    from open_webui.models.messages import MessageForm, Messages
    from open_webui.models.models import Model, Models
    from open_webui.models.notes import Note, Notes
    from open_webui.models.notifications import Notification
    from open_webui.models.oauth_sessions import OAuthSessions
    from open_webui.models.prompts import Prompt, Prompts
    from open_webui.models.skills import Skill, Skills
    from open_webui.models.tools import Tools
    from open_webui.models.users import User, UserModel, Users
    from open_webui.routers import comments, notifications
    from open_webui.routers.search import search_workspace
    from open_webui.utils.timers import claim_due_timers
    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError

LONG = '한' * 3000  # 9,000 bytes, above the JSON_VALUE default


@unittest.skipUnless(__name__ == '__main__', 'Run directly in a separate process')
class Dialects(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.key = uuid4().hex[:12]
        self.now = int(time.time())
        self.times = dict(created_at=self.now, updated_at=self.now)
        await Config.upsert({f'{feature}.enable': True for feature in ('comments', 'notifications', 'notes', 'canvas')})
        self.alice = await self.user('alice')
        self.bob = await self.user('bob')

    async def asyncTearDown(self):
        from open_webui.internal.db import async_engine

        await async_engine.dispose()

    async def add(self, *rows):
        async with get_async_db() as db:
            for row in rows:
                db.add(row)
                await db.flush()
            await db.commit()

    async def user(self, prefix, **values):
        uid = f'{prefix}-{self.key}'
        fields = dict(
            id=uid, name=prefix, role='user', email=f'{uid}@example.invalid', last_active_at=self.now, **self.times
        )
        await self.add(User(**{**fields, **values}))
        return await Users.get_user_by_id(uid)

    async def test_ping(self):
        await main.async_db_ping()

    async def test_user_delete(self):
        from open_webui.models.auths import Auth, Auths
        from open_webui.models.groups import Group, GroupMember
        from open_webui.models.teams import Team, TeamMember

        async def rows(user_id):
            async with get_async_db() as db:
                counts = []
                for model, column in (
                    (User, User.id),
                    (Auth, Auth.id),
                    (GroupMember, GroupMember.user_id),
                    (TeamMember, TeamMember.user_id),
                    (Chat, Chat.user_id),
                ):
                    counts.append(len((await db.execute(select(model).where(column == user_id))).all()))
                return counts

        group, team = uuid4().hex, uuid4().hex
        await self.add(
            Group(id=group, user_id=self.bob.id, name='g', description='', **self.times),
            Team(id=team, user_id=self.bob.id, name='t', **self.times),
        )
        for user in (self.alice, self.bob):
            await self.add(
                Auth(id=user.id, email=user.email, password='x'),
                GroupMember(id=uuid4().hex, group_id=group, user_id=user.id, **self.times),
                TeamMember(id=uuid4().hex, team_id=team, user_id=user.id, role='owner', **self.times),
            )
        await self.chat()

        # A failure partway leaves everything in place, including group and team membership.
        with mock.patch('open_webui.models.notifications.delete_user_notifications', side_effect=RuntimeError):
            self.assertFalse(await Auths.delete_auth_by_id(self.alice.id))
        self.assertEqual(await rows(self.alice.id), [1, 1, 1, 1, 1])

        self.assertTrue(await Auths.delete_auth_by_id(self.alice.id))
        self.assertEqual(await rows(self.alice.id), [0, 0, 0, 0, 0])
        self.assertEqual(await rows(self.bob.id), [1, 1, 1, 1, 0])

    async def test_delete_all_files(self):
        from open_webui.models.knowledge import Knowledge, KnowledgeFile
        from open_webui.routers import files as files_router

        file_ids = [uuid4().hex for _ in range(2)]
        knowledge = uuid4().hex
        await self.add(
            *(
                File(
                    id=id,
                    user_id=self.alice.id,
                    filename='a.txt',
                    path=f's3://bucket/app/{id}_a.txt',
                    data={},
                    meta={},
                    **self.times,
                )
                for id in file_ids
            ),
            Knowledge(id=knowledge, user_id=self.alice.id, name='k', description='', **self.times),
        )
        await self.add(
            KnowledgeFile(
                id=uuid4().hex, knowledge_id=knowledge, file_id=file_ids[0], user_id=self.alice.id, **self.times
            )
        )
        async with get_async_db() as db:
            expected = set((await db.scalars(select(File.path))).all())

        storage, vectors = mock.Mock(), mock.AsyncMock()
        vectors.has_collection.return_value = True
        with (
            mock.patch.object(files_router, 'Storage', storage),
            mock.patch.object(files_router, 'ASYNC_VECTOR_DB_CLIENT', vectors),
            mock.patch.object(files_router, 'publish_event', mock.AsyncMock()),
        ):
            async with get_async_db() as db:
                await files_router.delete_all_files(SimpleNamespace(), user=self.alice, db=db)

        self.assertEqual(set(storage.delete_files.call_args.args[0]), expected)
        storage.delete_all_files.assert_not_called()
        vectors.reset.assert_not_called()
        dropped = {call.kwargs['collection_name'] for call in vectors.delete_collection.await_args_list}
        self.assertLessEqual({f'file-{id}' for id in file_ids} | {knowledge}, dropped)
        self.assertFalse(any(name.startswith('user-memory') for name in dropped))
        async with get_async_db() as db:
            self.assertEqual((await db.scalars(select(File.id))).all(), [])

    async def test_channels(self):
        form = CreateChannelForm(type='dm', name='', user_ids=[self.bob.id])
        channel = await Channels.insert_new_channel(form, self.alice.id)
        self.assertEqual(channel.name, '')
        for user in (self.alice, self.bob):
            listed = await Channels.get_channels_by_user_id(user.id)
            self.assertIn(channel.id, [c.id for c in listed])
        message = await Messages.insert_new_message(MessageForm(content=''), channel.id, self.alice.id)
        self.assertEqual((await Messages.get_message_by_id(message.id)).content, '')
        app = dict(
            channel_id=channel.id, user_id=None, app_id=self.key, is_active=True, joined_at=self.now, **self.times
        )
        await self.add(ChannelMember(id=uuid4().hex, **app))
        with self.assertRaises(IntegrityError):
            await self.add(ChannelMember(id=uuid4().hex, **app))

    async def test_concurrent_joins(self):
        channel = await Channels.insert_new_channel(CreateChannelForm(type='', name='open'), self.alice.id)
        joins = [Channels.join_channel(channel.id, self.bob.id) for _ in range(4)]
        await asyncio.gather(Channels.update_member_mute_status(channel.id, self.bob.id, True), *joins)
        members = [m for m in await Channels.get_members_by_channel_id(channel.id) if m.user_id == self.bob.id]
        self.assertEqual(len(members), 1)

    async def test_concurrent_identity(self):
        def link(provider, sub, email=self.alice.email):
            return Users.link_oauth_sub(self.alice.id, provider, sub, email=email)

        self.assertIsNone(await link('idp', 'a', 'old@example.invalid'))
        linked = await asyncio.gather(*(link('idp', sub) for sub in 'abc'))
        self.assertEqual(sum(user is not None for user in linked), 1)
        await asyncio.gather(*(link(idp, 'x') for idp in ('one', 'two')))
        self.assertEqual(set((await Users.get_user_by_id(self.alice.id)).oauth), {'idp', 'one', 'two'})
        tokens = [{'access_token': str(i)} for i in range(4)]
        await asyncio.gather(*(OAuthSessions.replace_session(self.alice.id, 'mcp:x', token) for token in tokens))
        previous = await OAuthSessions.get_session_ids(self.alice.id, 'mcp:x')
        self.assertEqual(len(previous), 1)
        saved = await asyncio.gather(
            *(OAuthSessions.replace_session(self.alice.id, 'mcp:x', token, expected_ids=previous) for token in tokens)
        )
        self.assertEqual(sum(session_id is not None for session_id in saved), 1)

    async def test_email_case(self):
        with self.assertRaises(IntegrityError):
            await self.user('carol', email=self.alice.email.upper())

    async def test_empty_text(self):
        nameless = await self.user('nameless', name='')
        self.assertEqual(nameless.name, '')
        ids = {model: uuid4().hex for model in (Chat, Note, Canvas)}
        await self.add(
            Chat(id=ids[Chat], user_id=self.alice.id, title='', chat={}, meta={}, archived=False, **self.times),
            Note(id=ids[Note], user_id=self.alice.id, title='', data={}, **self.times),
            Canvas(id=ids[Canvas], user_id=self.alice.id, title='', data={}, **self.times),
        )
        async with get_async_db() as db:
            for model, id in ids.items():
                self.assertEqual((await db.get(model, id)).title, '')
        self.assertEqual((await Notes.get_note_by_id(ids[Note])).title, '')
        self.assertEqual([c.title for c in await Chats.get_chat_title_id_list_by_user_id(self.alice.id)], [''])

    async def chat(self, **values):
        id = uuid4().hex
        fields = dict(
            id=id, user_id=self.alice.id, title='Plan', chat={}, meta={}, archived=False, pinned=False, **self.times
        )
        await self.add(Chat(**{**fields, **values}))
        return id

    async def message(self, chat_id, role='assistant', **values):
        id = uuid4().hex
        fields = dict(
            id=id, chat_id=chat_id, user_id=self.alice.id, role=role, content='hello', done=True, **self.times
        )
        await self.add(ChatMessage(**{**fields, **values}))
        return id

    async def test_search(self):
        marker = 'needle' + self.key
        chat = await self.chat()
        await self.message(chat, 'user', content=LONG + marker)
        folder = uuid4().hex
        await self.add(Folder(id=folder, user_id=self.bob.id, name='shared', **self.times))
        child, note = uuid4().hex, uuid4().hex
        await self.add(
            Folder(id=child, user_id=self.bob.id, name='child', parent_id=folder, **self.times),
            AccessGrant(
                id=uuid4().hex,
                resource_type='folder',
                resource_id=folder,
                principal_type='user',
                principal_id=self.alice.id,
                permission='read',
                created_at=self.now,
            ),
            Note(
                id=note,
                user_id=self.bob.id,
                title='Note',
                folder_id=child,
                data={'content': {'md': LONG + marker}},
                meta={'properties': {"it's": {'type': 'list', 'value': ['red']}}},
                **self.times,
            ),
            Canvas(
                id=note,
                user_id=self.bob.id,
                title='Canvas',
                folder_id=child,
                data={'search_text': LONG + marker},
                **self.times,
            ),
        )
        found = await Chats.get_chats_by_user_id_and_search_text(self.alice.id, marker)
        self.assertEqual([c.id for c in found], [chat])
        self.assertFalse(await Chats.get_chats_by_user_id_and_search_text(self.bob.id, marker))
        async with get_async_db() as db:
            for query in ('', marker, 'plan'):
                result = await search_workspace(db, self.alice, query=query)
                found = {i.id.rpartition(':')[2] for i in result.items}
                self.assertIn(chat, found)
                self.assertEqual(note in found, query != 'plan')
        for query in (marker, "[it's:red]"):
            access = {'user_id': self.alice.id, 'group_ids': [], 'permission': 'read'}
            notes = await Notes.search_notes(self.alice.id, {'query': query, **access})
            self.assertEqual([n.id for n in notes.items], [note], query)
        for order in ('asc', 'desc'):
            filter = {
                'query': marker,
                'user_id': self.alice.id,
                'group_ids': [],
                'order_by': 'name',
                'direction': order,
            }
            self.assertEqual([c.id for c in (await Canvases.search_canvases(self.alice.id, filter)).items], [note])

    async def test_participants(self):
        chat = await self.chat()
        for user in (self.alice, self.bob):
            await self.message(chat, 'user', user_id=user.id)
        found = await Chats.get_participant_ids_by_chat_ids([chat])
        self.assertEqual(set(found[chat]), {self.alice.id, self.bob.id})

    async def test_usage_and_sessions(self):
        chat = await self.chat()
        output = [
            {'type': 'function_call', 'call_id': 'c1', 'name': 'lookup', 'status': 'completed', 'arguments': '{}'},
            {'type': 'function_call_output', 'call_id': 'c1', 'output': LONG, 'status': 'completed'},
            {'type': 'function_call_output', 'call_id': 'c2', 'output': [{'text': LONG}], 'status': 'completed'},
        ]
        await self.message(chat, 'user')
        answer = await self.message(
            chat, model_id='m' + self.key, usage={'input_tokens': 7, 'completion_tokens': 5}, output=output
        )
        summary = await ChatMessages.get_user_usage_summary(self.alice.id)
        usage = (await ChatMessages.get_token_usage_by_model())['m' + self.key]
        self.assertEqual((usage['input_tokens'], usage['output_tokens'], usage['message_count']), (7, 5, 1))
        self.assertIn(12, summary.values())
        async with get_async_db() as db:
            for hide in (False, True):
                sessions = await list_sessions(db, query='plan', hide_subagents=hide, order_by='title')
                self.assertIn(chat, str(sessions))
            self.assertIn('hello', str(await session_messages(db, chat)))
            events = (await message_events(db, chat, answer))['items']
            self.assertTrue(all(event['truncated'] for event in events[1:]))
            self.assertIn('text', events[2]['details'])
            trace = await session_trace(db, chat, include_chart=True)
            self.assertEqual(sum(item['name'] == 'lookup' for item in trace['items']), 1)
            self.assertEqual(trace['chart']['usage'][0]['input_tokens'], 7)

    async def test_catalog_filters(self):
        tag = 'Dev' + self.key
        file = uuid4().hex
        image = f'/api/v1/files/{file}/content'
        base = dict(user_id=self.alice.id, **self.times)
        for suffix, tags in (('tagged', [{'name': tag}]), ('plain', [])):
            id = suffix + self.key
            await self.add(
                Model(
                    id=id,
                    base_model_id='base',
                    name=id,
                    params={},
                    is_active=True,
                    meta={'tags': tags, 'profile_image_url': image, 'description': LONG},
                    **base,
                ),
                Prompt(
                    id=id, command=id, name=id, content='text', tags=[t['name'] for t in tags], is_active=True, **base
                ),
                Skill(id=id, name=id, content='text', data={}, meta={'note': LONG + tag}, is_active=True, **base),
            )
        for search, kind in ((Models.search_models, 'Model'), (Prompts.search_prompts, 'Prompt')):
            for tags, expected in (([tag.lower()], 'tagged'), ([''], 'plain')):
                found = await search(self.alice.id, {'tags': tags, 'query': self.key})
                self.assertEqual([item.id for item in found.items], [expected + self.key], kind)
        self.assertEqual((await Skills.search_skills(self.alice.id, {'query': tag})).total, 2)
        owners = await Models.get_model_owner_ids_by_file_id(
            file, self.alice.id, include_background=True, include_profile_image=True
        )
        self.assertEqual(len(owners), 2)
        self.assertEqual(await Tools.get_tool_owner_ids_by_file_id(file), {})
        self.assertEqual(await Notes.get_note_ids_by_file_id(file, self.alice.id), [])

    async def test_file_error(self):
        id = uuid4().hex
        await self.add(
            File(id=id, user_id=self.alice.id, filename='a', data={'status': 'failed', 'error': LONG}, **self.times)
        )
        self.assertEqual(await Files.get_file_status_by_id(id), {'status': 'failed', 'error': LONG})

    async def test_memory(self):
        for expected in ('skipped', None):
            result = await Memories.apply_memory_operations(self.alice.id, [{'action': 'add', 'content': LONG}])
        self.assertEqual(result[0]['status'], 'skipped')

    async def test_scim(self):
        user = await self.user('scim', oauth={'idp': {'sub': LONG}})
        found = await Users.get_scim_users({'email': user.email.upper()})
        self.assertEqual([u.id for u in found['users']], [user.id])
        self.assertIsNone(await Users.get_scim_user_by_id(self.alice.id))

    async def test_comments_and_inbox(self):
        note = uuid4().hex
        await self.add(Note(id=note, user_id=self.alice.id, title='Note', data={}, **self.times))
        base = dict(resource_type='note', resource_id=note, user_id=self.alice.id, **self.times)
        anchored, plain = str(uuid4()), str(uuid4())
        await self.add(
            Comment(id=anchored, content='a', meta={'anchor': {'text': 'x'}}, **base),
            Comment(id=plain, content='b', meta={'anchor': None}, **base),
        )
        async with get_async_db() as db:
            listed = await comments.list_comments(
                db, self.alice, SimpleNamespace(user_id=self.alice.id), 'note', note, None, None, 10, anchored=True
            )
            self.assertEqual(len(listed['items']), 1)
        request = SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(redis=None)), headers={}, client=None, state=SimpleNamespace()
        )
        async with get_async_db() as db:
            self.assertTrue(await comments.remove(request, plain, str(self.now), self.alice, db))
        item = uuid4().hex
        await self.add(
            Notification(
                id=item,
                user_id=self.alice.id,
                event_type='system.announcement',
                event_key=item,
                actor_type='system',
                data={'message': 'hi'},
                **self.times,
            )
        )
        async with get_async_db() as db:
            page = await notifications.open_inbox(self.alice, db)
            self.assertEqual(page['acknowledged_count'], 1)
        async with get_async_db() as db:
            self.assertTrue(await notifications.read_inbox_item(item, self.alice, db))

    async def test_automation_search(self):
        id = uuid4().hex
        await self.add(
            Automation(
                id=id,
                user_id=self.alice.id,
                name='daily',
                data={'prompt': LONG + self.key},
                is_active=False,
                **self.times,
            )
        )
        found = await Automations.search_automations(self.alice.id, query=self.key)
        self.assertIn(id, str(found))

    @unittest.skipIf(__name__ == '__main__' and engine.dialect.name == 'sqlite', 'SQLite has no row locks')
    async def test_claims(self):
        due = time.time_ns()
        data = {'triggers': [{'type': 'schedule', 'rrule': 'DTSTART:20300101T000000Z\nRRULE:FREQ=DAILY'}]}
        for _ in range(5):
            ids = [uuid4().hex for _ in range(8)]
            for id in ids:
                await self.add(
                    Automation(
                        id=id,
                        user_id=self.alice.id,
                        name='job',
                        data=data,
                        is_active=True,
                        next_run_at=due - 1,
                        **self.times,
                    ),
                    Calendar(
                        id=id,
                        user_id=self.alice.id,
                        name='cal',
                        data={'source': {'url': 'https://x' + LONG}},
                        **self.times,
                    ),
                )
                await self.chat(id=id, timer_at=due - 1, meta={'status': 'pending'})
            for claim, key in (
                (lambda: Automations.claim_due(due, limit=10), lambda row: row.id),
                (lambda: Calendars.claim_due_subscriptions(due, 10**12, limit=10), lambda row: row),
                (lambda: claim_due_timers(due, limit=10), lambda row: row[0]),
            ):
                claimed = [key(row) for batch in await asyncio.gather(*(claim() for _ in range(4))) for row in batch]
                # Earlier runs leave timers that become due again.
                while batch := await claim():
                    claimed += [key(row) for row in batch]
                self.assertEqual(len(claimed), len(set(claimed)))
                self.assertLessEqual(set(ids), set(claimed))


if __name__ == '__main__':
    unittest.main(verbosity=1)
