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
        conn = {'type': 'mcp', 'config': {'enable': True}, 'auth_type': 'oauth_2.1', 'info': {'id': 'probe'}, 'url': 'https://example.invalid'}
        config = SimpleNamespace(get=AsyncMock(return_value=[conn]), replace_if_unchanged=AsyncMock(side_effect=ValueError(MARKER)))
        manager = AsyncMock()
        manager.get_client_pair.return_value = (Mock(), Mock())
        manager._preflight_authorization_url.return_value = False
        info = Mock()
        info.model_dump.return_value = {'client_secret': MARKER}
        registration = AsyncMock(return_value=info)
        with patch.multiple(main, Config=config, oauth_client_manager=manager, ENABLE_TOOL_SERVERS=True,
                            authorized_mcp_connection=AsyncMock(return_value=conn),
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
            self.assertTrue(await main.register_client(Mock(), 'mcp:probe', Mock()))
            manager.ensure_client_from_config.assert_awaited_once_with('mcp:probe', expected=conn)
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

    async def test_webhook_spans(self):
        from fastapi import FastAPI
        from httpx import ASGITransport, AsyncClient
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
        from open_webui.utils.telemetry.instrumentors import fastapi_excluded_urls

        app = FastAPI()

        @app.post('/api/v1/channels/webhooks/{webhook_id}/{token}')
        async def webhook(webhook_id: str, token: str):
            return {'ok': True}

        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        with patch.dict(os.environ, OTEL_PYTHON_FASTAPI_EXCLUDED_URLS='/ignored'):
            FastAPIInstrumentor.instrument_app(app, tracer_provider=provider, excluded_urls=fastapi_excluded_urls())
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            with self.assertLogs('httpx', level='INFO'):
                response = await client.post('/api/v1/channels/webhooks/example/' + MARKER)
            self.assertEqual(response.status_code, 200)
            await client.get('/ignored')
            self.assertFalse(exporter.get_finished_spans())
            await client.get('/visible')
            self.assertTrue(exporter.get_finished_spans())
        FastAPIInstrumentor.uninstrument_app(app)
        provider.shutdown()

    async def test_mcp_destination_and_access(self):
        from time import time
        manager = oauth.OAuthClientManager(Mock())
        user = SimpleNamespace(id='u', role='admin')
        conn = {'type': 'mcp', 'config': {'enable': True}, 'url': 'https://one.invalid',
                'auth_type': 'oauth_2.1', 'info': {'id': 'x', 'oauth_client_info': 'first'}}
        lookup = AsyncMock(return_value=[conn])
        sessions = AsyncMock()
        session = SimpleNamespace(user_id='u', provider='mcp:x', expires_at=int(time()) + 3600,
                                  token={'access_token': MARKER, 'refresh_token': MARKER})
        sessions.get_session_by_provider_and_user_id.return_value = session
        with patch.multiple(oauth, ENABLE_TOOL_SERVERS=True, Config=SimpleNamespace(get=lookup),
                            OAuthSessions=sessions, get_verified_user_by_id=AsyncMock(return_value=user),
                            get_oauth_runtime_config=AsyncMock()), patch.multiple(
            main, ENABLE_TOOL_SERVERS=True, oauth_client_manager=manager
        ), patch.object(manager, '_refresh_token', new_callable=AsyncMock) as refresh, patch.object(
            manager, 'get_client_pair', new_callable=AsyncMock
        ) as pair, patch.object(oauth.aiohttp, 'ClientSession') as network:
            self.assertIsNone(await manager.get_oauth_token('u', 'mcp:x', connection=conn))
            session.token.update(_mcp_registration=oauth.mcp_registration(conn), _mcp_endpoint='https://one.invalid/token')
            self.assertIs(await manager.get_oauth_token('u', 'mcp:x', connection=conn), session.token)
            for replacement in (dict(conn, url='https://two.invalid'),
                                dict(conn, info={'id': 'x', 'oauth_client_info': 'second'})):
                lookup.return_value = [replacement]
                for force in (True, False):
                    self.assertIsNone(await manager.get_oauth_token('u', 'mcp:x', force, connection=replacement))
                self.assertIsNone(await manager._perform_token_refresh(session))
            refresh.assert_not_awaited()
            pair.assert_not_awaited()
            lookup.return_value = [conn]
            user.role = 'user'
            for enabled, status in ((True, 403), (False, 404)):
                conn['config']['enable'] = enabled
                with self.assertRaises(HTTPException) as denied:
                    await main.oauth_client_authorize('mcp:x', Mock(), Mock(), user=user)
                self.assertEqual(denied.exception.status_code, status)
            pair.assert_not_awaited()
            conn['config']['enable'] = True
            user.role = 'admin'
            client = AsyncMock()
            client.load_server_metadata.return_value = {'token_endpoint': 'https://two.invalid/token'}
            pair.return_value = (client, Mock())
            self.assertIsNone(await manager._perform_token_refresh(session))
            network.assert_not_called()

    async def test_mcp_callback_binding(self):
        from starlette.responses import Response

        manager = oauth.OAuthClientManager(Mock())
        user = SimpleNamespace(id='u', role='admin')
        conn = {'type': 'mcp', 'config': {'enable': True}, 'url': 'https://one.invalid',
                'auth_type': 'oauth_2.1', 'info': {'id': 'x', 'oauth_client_info': 'blob'}}
        client = AsyncMock()
        client.create_authorization_url.return_value = {'state': 'state', 'url': 'https://issuer.invalid/start'}
        client.load_server_metadata.return_value = {'token_endpoint': 'https://issuer.invalid/token'}
        client.authorize_access_token.return_value = {'access_token': MARKER, 'expires_in': 3600}
        request = Mock(query_params={'state': 'state'}, session={}, base_url='http://test')
        sessions = AsyncMock()
        sessions.get_sessions_by_user_id.return_value = []
        with patch.multiple(oauth, ENABLE_TOOL_SERVERS=True, OAuthSessions=sessions,
                            Config=SimpleNamespace(get=AsyncMock(return_value=[conn])),
                            get_verified_user_by_id=AsyncMock(return_value=user),
                            get_optional_verified_user_from_request=AsyncMock(return_value=user),
                            build_oauth_request_params=Mock(return_value={}),
                            should_send_oauth_resource=Mock(return_value=False)), patch.object(
            manager, 'get_client_pair', AsyncMock(return_value=(client, Mock(issuer=None, redirect_uris=[])))
        ):
            await manager.handle_authorize(request, 'mcp:x', 'u')
            state = client.save_authorize_data.call_args.kwargs
            client.framework.get_state_data.return_value = state
            conn['url'] = 'https://two.invalid'
            await manager.handle_callback(request, 'mcp:x', Response())
            client.authorize_access_token.assert_not_called()
            conn['url'] = 'https://one.invalid'
            await manager.handle_callback(request, 'mcp:x', Response())
            saved = sessions.create_session.call_args.kwargs['token']
            self.assertEqual(saved['_mcp_registration'], oauth.mcp_registration(conn))
            self.assertEqual(saved['_mcp_endpoint'], 'https://issuer.invalid/token')

    async def test_denied_login_does_not_change_role(self):
        from open_webui.routers import auths
        from starlette.responses import Response

        data = {'sub': 'sub', 'email': 'user@example.invalid'}
        manager = object.__new__(oauth.OAuthManager)
        manager.get_client = Mock(return_value=SimpleNamespace(userinfo=AsyncMock(return_value=data)))
        manager.get_user_role = AsyncMock(return_value='admin')
        request = Mock(base_url='http://test')
        request.app.state.oauth_manager = manager
        config = SimpleNamespace(ENABLE_OAUTH=True, OAUTH_SUB_CLAIM='sub', OAUTH_EMAIL_CLAIM='email',
                                 OAUTH_ALLOWED_DOMAINS=['*'], ENABLE_OAUTH_GROUP_MANAGEMENT=True,
                                 OAUTH_GROUPS_CLAIM='groups', OAUTH_BLOCKED_GROUPS=[], ENABLE_OAUTH_GROUP_CREATION=False)
        user = SimpleNamespace(id='u', role='user', archived_at=None, oauth={'idp': {'sub': 'sub'}})
        providers = {'idp': {}}
        settings = SimpleNamespace(get=AsyncMock(side_effect=lambda key, default=None:
            {'oauth.allowed_domains': ['*'], 'webui.url': 'http://test'}.get(key, default)))
        users = AsyncMock()
        users.get_user_by_oauth_sub.return_value = user
        groups = AsyncMock()
        groups.sync_oauth_memberships.return_value = None
        with patch.multiple(oauth, Users=users, Groups=groups, Config=settings, OAUTH_PROVIDERS=providers,
                            get_oauth_runtime_config=AsyncMock(return_value=config)), patch.multiple(
            auths, Users=users, Config=settings, ENABLE_OAUTH_TOKEN_EXCHANGE=True, OAUTH_PROVIDERS=providers,
            token_exchange_rate_limiter=None, OAUTH_TOKEN_EXCHANGE_TRUSTED_CLIENT_IDS=[]
        ):
            response = await manager.handle_callback(request, 'idp', Response(), user_data=data)
            self.assertIn('error=', response.headers['location'])
            with self.assertRaises(HTTPException) as denied:
                await auths.token_exchange(request, Response(), 'idp', SimpleNamespace(token='opaque'), db=None)
            self.assertEqual(denied.exception.status_code, 403)
            self.assertEqual(groups.sync_oauth_memberships.await_count, 2)
            users.update_user_role_by_id.assert_not_called()
            self.assertEqual(user.role, 'user')

    async def test_worker_cache(self):
        manager = oauth.OAuthClientManager(Mock())
        conn = {'type': 'mcp', 'config': {'enable': True}, 'auth_type': 'oauth_2.1', 'info': {'id': 'x', 'oauth_client_info': 'first'}}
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
            await sync({'groups': ['managed']})
            await oauth.Groups.sync_oauth_memberships('u', 'second', ['managed'], lambda _: False)
            await sync({'groups': []})
            self.assertEqual(refresh.await_count, 5)
            await oauth.Groups.add_users_to_group('managed', ['u'])
            await oauth.Groups.sync_oauth_memberships('u', 'second', [], lambda _: False)
            async with get_async_db() as session:
                grant = await session.scalar(select(GroupMember).where(GroupMember.group_id == 'managed'))
                self.assertIsNone(grant.oauth_provider)
                self.assertEqual(grant.provider_grants(), set())

            from reconcile_oauth_memberships import reconcile
            plan = [dict(id=grant.id, group_id='managed', user_id='u', provider='idp')]
            self.assertEqual(await reconcile(plan), 1)
            with self.assertRaises(ValueError):
                await reconcile(plan + [dict(plan[0], id='missing')], apply=True)
            self.assertEqual(await reconcile(plan, apply=True), 1)
            await sync({'groups': []})
            async with get_async_db() as session:
                self.assertIsNone(await session.get(GroupMember, grant.id))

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
        url = 'https://api.example.com'
        ambiguous = 'openai.api_configs.https://unknown.invalid.headers.x.key'
        await Config.upsert({'openai.api_base_urls': [url], 'openai.api_configs.' + url + '.headers.x.key': 'value',
                             ambiguous: 'keep'})
        await Config.repair_config_rows()
        self.assertEqual((await Config.get('openai.api_configs'))[url], {'headers': {'x': {'key': 'value'}}})
        self.assertEqual(await Config.get(ambiguous), 'keep')
        await Config.upsert({'servers': ['b', 'a']})
        self.assertFalse(await Config.replace_if_unchanged('servers', ['a', 'b'], ['c']))
        self.assertTrue(await Config.replace_if_unchanged('servers', ['b', 'a'], ['d']))
        self.assertEqual(await Config.get('servers'), ['d'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
