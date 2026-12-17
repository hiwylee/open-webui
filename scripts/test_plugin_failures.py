"""Offline diagnostics tests. Run with the backend on PYTHONPATH and no startup migrations."""
import os
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

if __name__ == '__main__':
    workdir = tempfile.TemporaryDirectory()
    os.environ.update(
        STATIC_DIR=os.path.join(workdir.name, 'static'), DATA_DIR=workdir.name,
        ENABLE_DB_MIGRATIONS='false', OFFLINE_MODE='true', DATABASE_HOST='', DATABASE_SCHEMA='',
        DATABASE_TYPE='sqlite', DATABASE_URL=f'sqlite:///{workdir.name}/probe.db', VECTOR_DB='chroma',
    )

    from fastapi import HTTPException
    import open_webui.main as main
    from open_webui.utils import oauth, plugin

MARKER = 'SYNTHETIC_IDENTIFIER_DO_NOT_LOG'


@unittest.skipUnless(__name__ == '__main__', 'Run directly in a separate process')
class Diagnostics(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.functions = AsyncMock(return_value=[])
        self.tools = AsyncMock(return_value=[])
        self.sandbox = AsyncMock(return_value=None)
        self.install = Mock()
        self.enterContext(patch.multiple(
            plugin, ENABLE_FUNCTIONS=True, ENABLE_TOOLS=True,
            Functions=SimpleNamespace(get_functions=self.functions), Tools=SimpleNamespace(get_tools=self.tools),
            get_tool_sandbox_engine=self.sandbox, install_frontmatter_requirements=self.install,
        ))

    async def test_queries(self):
        for source, expected in [(self.functions, 'querying active functions'), (self.tools, 'querying active tools'),
                                 (self.sandbox, 'checking tool sandbox')]:
            source.side_effect = RuntimeError(MARKER)
            with self.assertLogs(plugin.log, 'ERROR') as logs:
                await plugin.install_tool_and_function_dependencies()
            source.side_effect = None
            self.assertIn(expected, str(logs.output))
            self.assertNotIn(MARKER, str(logs.output))
            self.install.assert_not_called()

    async def test_sandbox_and_install(self):
        self.sandbox.return_value = 'sandbox'
        await plugin.install_tool_and_function_dependencies()
        self.tools.assert_not_awaited()
        self.install.assert_not_called()
        self.functions.return_value = [SimpleNamespace(content='probe')]
        self.install.side_effect = RuntimeError(MARKER)
        with patch.object(plugin, 'extract_frontmatter', return_value={'requirements': 'mock-package'}):
            with self.assertLogs(plugin.log, 'ERROR') as logs:
                await plugin.install_tool_and_function_dependencies()
        self.install.assert_called_once_with('mock-package')
        self.assertIn('installing packages', str(logs.output))
        self.assertNotIn(MARKER, str(logs.output))

    async def test_oauth_failure(self):
        conn = {'type': 'mcp', 'auth_type': 'oauth_2.1', 'info': {'id': 'probe'}, 'url': 'https://example.invalid'}
        config = SimpleNamespace(get=AsyncMock(return_value=[conn]), replace_if_unchanged=AsyncMock(side_effect=ValueError(MARKER)))
        manager = AsyncMock()
        manager.get_client_pair.return_value = (Mock(), Mock())
        manager._preflight_authorization_url.return_value = False
        info = Mock()
        info.model_dump.return_value = {'client_secret': MARKER}
        registration = AsyncMock(return_value=info)
        with patch.multiple(main, Config=config, oauth_client_manager=manager, ENABLE_TOOL_SERVERS=True,
                            get_oauth_client_info_with_dynamic_client_registration=registration):
            for source in (config.replace_if_unchanged, registration, config.get):
                source.side_effect = ValueError(MARKER)
                with self.assertLogs(main.log, 'ERROR') as logs, self.assertRaises(HTTPException) as caught:
                    await main.oauth_client_authorize('mcp:probe', Mock(), Mock(), user=Mock())
                self.assertEqual(caught.exception.status_code, 500)
                self.assertNotIn(MARKER, str(logs.output) + caught.exception.detail)
                source.side_effect = None
            config.replace_if_unchanged.assert_awaited_once()
            config.replace_if_unchanged.return_value = False
            manager.ensure_client_from_config.return_value = Mock()
            self.assertTrue(await main.register_client(Mock(), 'mcp:probe'))
            manager.ensure_client_from_config.assert_awaited_once_with('mcp:probe')
        manager.remove_client.assert_not_called()

    def test_callback_and_encryption(self):
        for exc in (ValueError(MARKER), HTTPException(400, MARKER), KeyError(MARKER)):
            self.assertNotIn(MARKER, oauth._build_oauth_callback_error_message(exc))
        with patch.object(oauth.FERNET, 'encrypt', side_effect=RuntimeError(MARKER)):
            with self.assertLogs(oauth.log, 'ERROR') as logs, self.assertRaises(RuntimeError):
                oauth.encrypt_data({'client_secret': MARKER})
            self.assertNotIn(MARKER, str(logs.output))


@unittest.skipUnless(__name__ == '__main__', 'Run directly in a separate process')
class MetadataRegression(unittest.IsolatedAsyncioTestCase):
    async def test_pip_failure(self):
        with patch.multiple(plugin, ENABLE_PIP_INSTALL_FRONTMATTER_REQUIREMENTS=True, OFFLINE_MODE=False,
                            PIP_PACKAGE_INDEX_OPTIONS=[MARKER], _installed_requirements=set()), patch.object(
            subprocess, 'check_call', side_effect=subprocess.CalledProcessError(1, [MARKER])
        ) as install, self.assertRaises(RuntimeError) as error:
            plugin.install_frontmatter_requirements('synthetic-package')
        self.assertNotIn(MARKER, str(error.exception))
        for stream in ('stdout', 'stderr'):
            self.assertEqual(install.call_args.kwargs[stream], subprocess.DEVNULL)

    async def test_preflight(self):
        client = AsyncMock()
        client.create_authorization_url.return_value = {'url': 'https://example.invalid'}
        with patch.object(oauth, 'build_oauth_request_params', return_value={}), patch.object(
            oauth.aiohttp, 'ClientSession'
        ) as session:
            http = session.return_value.__aenter__.return_value
            http.get = Mock(return_value=session.return_value)
            response = http
            response.status = 400
            for mime, body in [('text/plain', 'invalid_client ' + MARKER),
                               ('application/json', '{"error":"invalid_client","error_description":"' + MARKER + '"}')]:
                response.headers = {'content-type': mime}
                response.text = AsyncMock(return_value=body)
                with self.assertLogs(oauth.log, 'WARNING') as logs:
                    self.assertFalse(await oauth.OAuthClientManager._preflight_authorization_url(None, client, Mock(redirect_uris=[])))
                self.assertNotIn(MARKER, str(logs.output))

    async def test_webhook_logs(self):
        import logging
        from starlette.requests import Request
        from open_webui.utils.audit import AuditContext, AuditLoggingMiddleware

        path = '/api/v1/channels/webhooks/test/' + MARKER
        access = logging.getLogger('uvicorn.access')
        record = access.makeRecord(access.name, logging.INFO, '', 1, '%s - "%s %s HTTP/%s" %d',
                                   ('local', 'POST', path, '1.1', 200), None)
        self.assertTrue(access.filter(record))
        self.assertNotIn(MARKER, record.getMessage() + repr(record.args))
        request = Request(dict(type='http', method='POST', path=path, headers=[], query_string=b''))
        request.state.audit_request_id = 'test'
        audit = AuditLoggingMiddleware(Mock())
        audit.audit_logger = Mock()
        audit._get_authenticated_user = AsyncMock(return_value=None)
        await audit._log_audit_entry(request, AuditContext())
        self.assertNotIn(MARKER, audit.audit_logger.write.call_args.args[0].request_uri)
        self.assertEqual(request.url.path, path)

    async def test_worker_cache(self):
        manager = oauth.OAuthClientManager(Mock())
        conn = {'type': 'mcp', 'auth_type': 'oauth_2.1', 'info': {'id': 'x', 'oauth_client_info': 'first'}}
        get = AsyncMock(return_value=[conn])
        manager.oauth.register = Mock(side_effect=[object(), object()])
        with patch.multiple(oauth, ENABLE_TOOL_SERVERS=True, Config=SimpleNamespace(get=get),
                            resolve_oauth_client_info=Mock(return_value={}),
                            recover_oauth_client_metadata=AsyncMock(return_value={}),
                            OAuthClientInformationFull=Mock(return_value=Mock(server_metadata=None))):
            first = await manager.get_client('mcp:x')
            self.assertIsNotNone(first)
            self.assertIs(await manager.get_client('mcp:x'), first)
            conn['info']['oauth_client_info'] = 'second'
            second = await manager.get_client('mcp:x')
            self.assertIsNotNone(second)
            self.assertIsNot(first, second)
            get.return_value = []
            self.assertIsNone(await manager.get_client_info('mcp:x'))
            self.assertNotIn('mcp:x', manager.clients)

    async def test_group_revocation(self):
        from open_webui.internal.db import engine, get_async_db
        from open_webui.models.groups import Group, GroupMember
        from sqlalchemy import select

        Group.__table__.create(engine)
        GroupMember.__table__.create(engine)
        async with get_async_db() as session:
            for name in ('managed', 'local', 'manual', 'other'):
                session.add(Group(id=name, name=name, description='', user_id='u', created_at=1, updated_at=1))
            await session.flush()
            for name, provider in [('local', 'idp'), ('manual', None), ('other', 'other')]:
                session.add(GroupMember(id=name, group_id=name, user_id='u', oauth_provider=provider))
            await session.commit()

        config = SimpleNamespace(OAUTH_GROUPS_CLAIM='groups', OAUTH_BLOCKED_GROUPS=['local'],
                                 ENABLE_OAUTH_GROUP_CREATION=False)

        async def sync(claims, token=None):
            await oauth.OAuthManager.update_user_groups(
                None, None, Mock(id='u'), claims, {}, provider='idp', token_claims=token
            )

        with patch.multiple(oauth, get_oauth_runtime_config=AsyncMock(return_value=config),
                            publish_event=AsyncMock()), patch(
            'open_webui.models.groups.refresh_group_sessions', new_callable=AsyncMock
        ) as refresh:
            for token in (None, {}):
                await sync({}, token)
                await sync({'groups': ['managed', 'manual']}, token)
                for claims in ({}, {'groups': 42}, {'groups': [None]}, {'groups': ''}):
                    with self.assertRaises(HTTPException) as denied:
                        await sync(claims, token)
                    self.assertEqual(denied.exception.status_code, 403)
                await sync({'groups': []}, token)
                async with get_async_db() as session:
                    ids = set(await session.scalars(select(GroupMember.group_id)))
                    self.assertEqual(ids, {'manual', 'local', 'other'})
            self.assertEqual(refresh.await_count, 4)

    async def test_team_move(self):
        from open_webui.internal.db import engine
        from open_webui.models.teams import Team, TeamMember, User
        from test_oracle_metadata import check_team_move

        for table in (Team, TeamMember, User):
            table.__table__.create(engine)
        with patch('open_webui.models.teams.refresh_group_sessions', new_callable=AsyncMock):
            await check_team_move()

    async def test_config(self):
        from open_webui.internal import db
        from open_webui.models.config import Config
        from open_webui.models.groups import GroupModel

        with patch.object(db, 'ORACLE_METADATA_WALLET', True), self.assertRaises(ValueError):
            db.oracle_engine_kwargs('oracle+oracledb://other')
        group = GroupModel(id='g', name='그룹', user_id='u', created_at=1, updated_at=1, description=None)
        self.assertEqual(group.description, '')
        Config.__table__.create(db.engine)
        await Config.upsert({
            'user.permissions': {'chat': {'keep': True}}, 'user.permissions.chat.edit': False,
            'user.permissions.chat.extra': None, 'user.permissions.chat.keep': False, 'openai.api_configs': {'0': {'key': 'keep'}},
            'openai.api_configs.0.enable': False, 'old_%.a': 1, 'old_%.b': 2, 'new.b': 3,
            'oldX%.a': 4, 'OLD_%.a': 5, 'old_abc.a': 6,
        })
        for _ in range(2):
            await Config.repair_config_rows()
            await Config.rename_prefix('old_%', 'new')
        self.assertEqual(await Config.get('user.permissions'), {'chat': {'keep': True, 'edit': False, 'extra': None}})
        self.assertIs(await Config.get('user.permissions.chat.keep'), False)
        self.assertEqual(await Config.get('openai.api_configs'), {'0': {'key': 'keep', 'enable': False}})
        expected = {'new.a': 1, 'old_%.b': 2, 'new.b': 3, 'oldX%.a': 4, 'OLD_%.a': 5, 'old_abc.a': 6}
        self.assertEqual(await Config.get_many(*expected, 'old_%.a', 'user.permissions.chat.edit'), expected)
        await Config.upsert({'models.default_params': {'a': True, 'b': False, 'c': [True]},
                             'models.default_params.a': 1, 'models.default_params.b': 0,
                             'models.default_params.c': [1]})
        await Config.repair_config_rows()
        params = await Config.get('models.default_params')
        self.assertIs(params['a'], True)
        self.assertIs(params['b'], False)
        for suffix in ('a', 'b', 'c'):
            self.assertIsNotNone(await Config.get('models.default_params.' + suffix))
        await Config.upsert({'servers': ['b', 'a']})
        self.assertFalse(await Config.replace_if_unchanged('servers', ['a', 'b'], ['c']))
        self.assertTrue(await Config.replace_if_unchanged('servers', ['b', 'a'], ['d']))
        self.assertEqual(await Config.get('servers'), ['d'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
