import io
from datetime import timedelta
from unittest.mock import patch
from urllib.error import HTTPError

from django.core.management import call_command, CommandError
from django.test import TestCase
from django.utils import timezone

from . import forward_bot as bot
from .models import ForwardPost, ForwardSchedule


class ForwardBotTests(TestCase):
    def setUp(self):
        env = patch.dict('os.environ', {'FORWARD_BOT_TOKEN': 'separate-token', 'FORWARD_BOT_ADMIN_ID': '42',
                                      'FORWARD_BOT_SITE_ORIGIN': 'https://video.example'})
        env.start(); self.addCleanup(env.stop)
        api = patch('videos.forward_bot.call', return_value={'message_id': 99})
        self.api = api.start(); self.addCleanup(api.stop)

    def send(self, text='', message_id=10, sender=42, **fields):
        return self.client.post('/telegram/forward/webhook/', {'message': {
            'from': {'id': sender}, 'chat': {'id': sender, 'type': 'private'},
            'message_id': message_id, 'text': text, **fields}}, content_type='application/json',
            headers={'X-Telegram-Bot-Api-Secret-Token': bot.secret()})

    def callback(self, action, sender=42):
        return self.client.post('/telegram/forward/webhook/', {'callback_query': {
            'id': 'callback', 'from': {'id': sender}, 'data': 'f:' + action,
            'message': {'chat': {'id': sender, 'type': 'private'}}}}, content_type='application/json',
            headers={'X-Telegram-Bot-Api-Secret-Token': bot.secret()})

    def setting(self, **kwargs):
        return ForwardSchedule.objects.create(owner_id='42', channel_id='-100123',
            next_due=timezone.now() - timedelta(hours=5), **kwargs)

    def post(self, setting, number=1, **kwargs):
        return ForwardPost.objects.create(owner=setting, source_message_id=number,
                                         fingerprint=str(number), summary='https://example.com', **kwargs)

    def test_owner_and_webhook_secret_required(self):
        self.send('https://example.com', sender=5)
        self.callback('start', sender=5)
        self.assertFalse(ForwardSchedule.objects.exists())
        self.api.assert_not_called()
        self.assertEqual(self.client.post('/telegram/forward/webhook/', {}, content_type='application/json').status_code, 403)

    def test_bulk_duplicate_and_hidden_caption_links(self):
        for number in range(1, 201):
            self.assertEqual(self.send(f'https://disk.example/{number}', message_id=number).status_code, 200)
        self.send('https://disk.example/1', message_id=999)
        self.send('', message_id=1000, caption='Watch', caption_entities=[{'type': 'text_link', 'url': 'https://example.com/watch'}])
        self.assertEqual(ForwardPost.objects.count(), 201)
        self.assertTrue(ForwardSchedule.objects.get().paused)
        self.assertLess(self.api.call_count, 25)

    def test_channel_verification_and_explicit_start(self):
        self.callback('connect')
        self.api.side_effect = [{'id': -100123, 'type': 'channel', 'title': 'Private'}, {'id': 88},
                               {'status': 'administrator', 'can_post_messages': True}, {}]
        self.send('', forward_origin={'type': 'channel', 'chat': {'id': -100123}})
        setting = ForwardSchedule.objects.get()
        self.assertEqual(setting.channel_id, '-100123')
        self.assertTrue(setting.paused)
        self.api.side_effect = None
        self.callback('minutes:30'); self.callback('start')
        setting.refresh_from_db()
        self.assertEqual(setting.interval_minutes, 30)
        self.assertFalse(setting.paused)
        due = setting.next_due
        self.callback('start'); setting.refresh_from_db()
        self.assertEqual(setting.next_due, due)

    def test_channel_without_permission_not_connected(self):
        self.callback('connect')
        self.api.side_effect = [{'id': -100123, 'type': 'channel'}, {'id': 88},
                               {'status': 'administrator', 'can_post_messages': False}, {}]
        self.send('-100123')
        self.assertEqual(ForwardSchedule.objects.get().channel_id, '')

    def test_due_fifo_no_catchup_and_pause(self):
        setting = self.setting(paused=False)
        first = self.post(setting); self.post(setting, 2)
        self.assertTrue(bot.process_next())
        self.api.assert_called_once_with('copyMessage', chat_id='-100123', from_chat_id='42', message_id=1)
        first.refresh_from_db(); self.assertEqual(first.status, 'sent')
        self.assertEqual(first.sent_message_id, 99)
        self.assertFalse(bot.process_next())
        self.callback('pause')
        ForwardSchedule.objects.update(next_due=timezone.now() - timedelta(minutes=1))
        self.assertFalse(bot.process_next())

    def test_timeout_requires_review_instead_of_duplicate(self):
        setting = self.setting(paused=False)
        post = self.post(setting)
        self.api.side_effect = OSError('timeout')
        self.assertTrue(bot.process_next())
        post.refresh_from_db(); self.assertEqual(post.status, 'uncertain')
        ForwardSchedule.objects.update(next_due=timezone.now() - timedelta(minutes=1))
        self.assertFalse(bot.process_next())
        self.api.side_effect = None
        self.callback(f'retry:{post.pk}')
        self.assertTrue(bot.process_next())

    def test_crashed_claim_becomes_uncertain(self):
        setting = self.setting(paused=False)
        post = self.post(setting, status='sending', claimed_at=timezone.now() - timedelta(minutes=6))
        self.assertFalse(bot.process_next())
        post.refresh_from_db(); self.assertEqual(post.status, 'uncertain')

    def test_rejection_and_remove_and_clear(self):
        setting = self.setting(paused=False)
        post = self.post(setting)
        self.api.side_effect = HTTPError('redacted', 403, 'Forbidden', {}, None)
        bot.process_next(); post.refresh_from_db(); self.assertEqual(post.status, 'failed')
        self.api.side_effect = None
        self.callback(f'remove:{post.pk}')
        post.refresh_from_db(); self.assertEqual(post.status, 'cancelled')
        self.post(setting, 2)
        self.callback('clear'); self.assertTrue(ForwardPost.objects.filter(status='queued').exists())
        self.callback('clear_yes'); self.assertFalse(ForwardPost.objects.filter(status='queued').exists())

    def test_setup_checks_identity_and_preserves_webhook(self):
        self.api.side_effect = [{'username': 'WrongBot'}]
        with self.assertRaises(CommandError): call_command('configure_forward_bot', stdout=io.StringIO())
        self.api.side_effect = [{'username': 'VideoForwarbot'}, {'url': 'https://other.example'}]
        with self.assertRaises(CommandError): call_command('configure_forward_bot', stdout=io.StringIO())

    def test_setup_registers_separate_webhook_and_menu(self):
        self.api.side_effect = [{'username': 'VideoForwarbot'}, {'url': ''}, {}, {}, {}]
        call_command('configure_forward_bot', stdout=io.StringIO())
        methods = [c.args[0] for c in self.api.call_args_list]
        self.assertEqual(methods, ['getMe', 'getWebhookInfo', 'setWebhook', 'setMyCommands', 'setChatMenuButton'])
        self.assertEqual(self.api.call_args_list[2].kwargs['url'], 'https://video.example/telegram/forward/webhook/')

    @patch.dict('os.environ', {'FORWARD_BOT_HOST': 'supabase'})
    def test_supabase_handoff_disables_render_setup_delivery_and_webhook(self):
        setting = self.setting(paused=False)
        self.post(setting)
        call_command('configure_forward_bot', stdout=io.StringIO())
        self.assertFalse(bot.process_next())
        self.assertEqual(self.send('https://example.com/').status_code, 410)
        self.api.assert_not_called()
