"""Offline diagnostics tests. Run with the backend on PYTHONPATH and no startup migrations."""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

if __name__ == '__main__':
    workdir = tempfile.TemporaryDirectory()
    os.environ.update(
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
        conn = {'type': 'mcp', 'info': {'id': 'probe'}, 'url': 'https://example.invalid'}
        config = SimpleNamespace(get=AsyncMock(return_value=[conn]), upsert=AsyncMock(side_effect=ValueError(MARKER)))
        manager = AsyncMock()
        manager._preflight_authorization_url.return_value = False
        info = Mock()
        info.model_dump.return_value = {'client_secret': MARKER}
        registration = AsyncMock(return_value=info)
        with patch.multiple(main, Config=config, oauth_client_manager=manager, ENABLE_TOOL_SERVERS=True,
                            get_oauth_client_info_with_dynamic_client_registration=registration):
            for source in (config.upsert, registration, config.get):
                source.side_effect = ValueError(MARKER)
                with self.assertLogs(main.log, 'ERROR') as logs, self.assertRaises(HTTPException) as caught:
                    await main.oauth_client_authorize('mcp:probe', Mock(), Mock(), user=Mock())
                self.assertEqual(caught.exception.status_code, 500)
                self.assertNotIn(MARKER, str(logs.output) + caught.exception.detail)
                source.side_effect = None
        config.upsert.assert_awaited_once()
        manager.remove_client.assert_not_called()

    def test_callback_and_encryption(self):
        for exc in (ValueError(MARKER), HTTPException(400, MARKER), KeyError(MARKER)):
            self.assertNotIn(MARKER, oauth._build_oauth_callback_error_message(exc))
        with patch.object(oauth.FERNET, 'encrypt', side_effect=RuntimeError(MARKER)):
            with self.assertLogs(oauth.log, 'ERROR') as logs, self.assertRaises(RuntimeError):
                oauth.encrypt_data({'client_secret': MARKER})
            self.assertNotIn(MARKER, str(logs.output))


if __name__ == '__main__':
    unittest.main(verbosity=2)
