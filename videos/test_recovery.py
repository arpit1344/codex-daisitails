from datetime import datetime, timedelta
from unittest.mock import patch
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.test import TestCase


class AdminRecoveryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser('admin', password='Old-password-284!')
        env = patch.dict('os.environ', {'DJANGO_SUPERUSER_USERNAME': 'admin',
            'TELEGRAM_BOT_TOKEN': 'test-token', 'TELEGRAM_ADMIN_ID': '42',
            'TELEGRAM_WEBHOOK_SECRET': 'test-secret', 'TELEGRAM_SITE_ORIGIN': 'https://video.example'})
        env.start()
        self.addCleanup(env.stop)

    def request_link(self, wire, owner=42):
        response = self.client.post('/telegram/webhook/', {'message': {'from': {'id': owner},
            'chat': {'type': 'private'}, 'text': '/resetpassword'}}, content_type='application/json',
            headers={'X-Telegram-Bot-Api-Secret-Token': 'test-secret'})
        self.assertEqual(response.status_code, 200)
        return wire.call_args.kwargs['text'].splitlines()[1] if wire.called else None

    def test_login_has_recovery_link_and_public_site_hides_admin_link(self):
        self.assertContains(self.client.get('/admin/login/'), '/admin/password-reset/')
        self.assertContains(self.client.get('/admin/password-reset/'), 'reset_password')
        self.assertNotContains(self.client.get('/videos/'), 'Admin login')

    @patch('videos.telegram.bot_call')
    def test_only_owner_receives_a_reset_link(self, wire):
        self.assertIsNone(self.request_link(wire, owner=7))
        wire.assert_not_called()
        link = self.request_link(wire)
        self.assertTrue(link.startswith('https://video.example/admin/reset/'))
        self.assertTrue(wire.call_args.kwargs['protect_content'])

    @patch('videos.telegram.bot_call')
    def test_reset_requires_strong_password_and_link_is_single_use(self, wire):
        path = urlsplit(self.request_link(wire)).path
        confirm = self.client.get(path)
        self.assertEqual(confirm.status_code, 302)
        target = confirm.url
        weak = self.client.post(target, {'new_password1': '123', 'new_password2': '123'})
        self.assertEqual(weak.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('Old-password-284!'))
        password = 'New-password-4982-secure!'
        reset = self.client.post(target, {'new_password1': password, 'new_password2': password})
        self.assertRedirects(reset, '/admin/reset-complete/')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(password))
        self.assertContains(self.client.get(path), 'Reset link expired or invalid')

    @patch('videos.telegram.bot_call')
    def test_reset_link_expires_after_fifteen_minutes(self, wire):
        now = datetime.now()
        with patch.object(default_token_generator, '_now', return_value=now):
            path = urlsplit(self.request_link(wire)).path
        with patch.object(default_token_generator, '_now', return_value=now + timedelta(seconds=901)):
            self.assertContains(self.client.get(path), 'Reset link expired or invalid')
