import contextlib
import io
from pathlib import Path
from types import SimpleNamespace
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

from scripts import setup_supabase_forward_bot as setup


class InstallerTests(unittest.TestCase):
    def run_installer(self, fail=False, menu_missing=False):
        ref = 'kminbtmihrqwdnyievzp'
        target = f'https://{ref}.supabase.co/functions/v1/forward-webhook'
        paths, commands = [], []

        def run(arguments, **kwargs):
            commands.append(arguments)
            self.assertEqual(arguments[-1], '--yes')
            for flag in ('--env-file', '--file'):
                if flag in arguments:
                    path = Path(arguments[arguments.index(flag) + 1])
                    self.assertTrue(path.exists()); paths.append(path)
                    contents = path.read_text()
                    self.assertNotIn(contents, ' '.join(arguments))
            return SimpleNamespace(returncode=1 if fail else 0)

        def telegram(token, method, **data):
            if menu_missing and method == 'setMyCommands':
                raise HTTPError('https://api.telegram.org/bot999:private_test_token/setMyCommands', 400, 'Bad Request', {}, None)
            if method == 'getMe': return {'username': 'VideoForwarbot'}
            if method == 'getWebhookInfo':
                return {'url': target}
            return True

        output = io.StringIO()
        with patch('sys.argv', ['setup', '--project-ref', ref, '--configure-only']), \
                patch.object(setup, 'getpass', return_value='999:private_test_token'), \
                patch('builtins.input', return_value='42'), \
                patch.object(setup.shutil, 'which', return_value='npx.cmd'), \
                patch.object(setup.subprocess, 'run', side_effect=run), \
                patch.object(setup, 'telegram', side_effect=telegram), \
                patch.object(setup, 'post', return_value={'ok': True}), \
                contextlib.redirect_stdout(output):
            if fail:
                with self.assertRaises(RuntimeError): setup.main()
            else: setup.main()
        self.assertNotIn('private_test_token', output.getvalue())
        self.assertTrue(all(not path.exists() for path in paths))
        return commands

    def test_cli_configures_secrets_and_vault_without_service_key_or_redeploy(self):
        commands = self.run_installer()
        self.assertEqual(len(commands), 2)
        self.assertIn('secrets', commands[0])
        self.assertIn('query', commands[1])
        self.assertIn('--remote=kminbtmihrqwdnyievzp', commands[1])

    def test_secret_temp_file_removed_on_cli_failure(self):
        commands = self.run_installer(fail=True)
        self.assertEqual(len(commands), 1)

    def test_menu_chat_not_started_is_nonfatal_and_does_not_leak_token(self):
        self.assertEqual(len(self.run_installer(menu_missing=True)), 2)


if __name__ == '__main__':
    unittest.main()
