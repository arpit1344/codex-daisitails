from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from .models import TelegramDestination, TelegramVideoJob, Video
from .telegram_channels import connect
from .telegram_jobs import enqueue_share, process_next


class ChannelTests(TestCase):
    def setUp(self):
        menu = patch('videos.telegram_menu.bot_call')
        menu.start(); self.addCleanup(menu.stop)
        environment = patch.dict('os.environ', {'TELEGRAM_ADMIN_ID': '42', 'TELEGRAM_BOT_TOKEN': 'test-token',
            'TELEGRAM_SITE_ORIGIN': 'https://video.example', 'TELEGRAM_WEBHOOK_SECRET': 'secret'})
        environment.start()
        self.addCleanup(environment.stop)

    @patch('videos.telegram_channels.bot_call')
    def test_channel_must_grant_post_messages_permission(self, call):
        call.side_effect = [{'id': -100123, 'type': 'channel', 'title': 'My channel'}, {'id': 9},
                            {'status': 'administrator', 'can_post_messages': False}]
        with self.assertRaises(ValueError):
            connect('-100123')
        self.assertFalse(TelegramDestination.objects.exists())

    @patch('videos.telegram_channels.bot_call')
    def test_private_channel_forward_connects_only_after_owner_requests_it(self, call):
        call.side_effect = [None, {'id': -100123, 'type': 'channel', 'title': 'My channel'}, {'id': 9},
                            {'status': 'administrator', 'can_post_messages': True}, None]
        def send(message):
            return self.client.post('/telegram/webhook/', {'message': {'from': {'id': 42},
                'chat': {'type': 'private'}, **message}}, content_type='application/json',
                headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'})
        self.assertEqual(send({'text': '/connect'}).status_code, 200)
        self.assertEqual(send({'text': 'Channel post', 'forward_origin': {'type': 'channel',
                         'chat': {'id': -100123}}}).status_code, 200)
        setting = TelegramDestination.objects.get()
        self.assertEqual(setting.chat_id, '-100123')
        self.assertFalse(setting.awaiting_forward)

    @patch('videos.telegram_jobs.send_preview')
    def test_channel_retry_does_not_resend_owner_preview(self, send):
        TelegramDestination.objects.create(owner_id='42', chat_id='-100123')
        video = Video.objects.create(title='Clip', slug='telegram-' + 'a' * 32,
                                     file='videos/clip.mp4', is_published=True)
        job = enqueue_share(video)
        send.side_effect = [None, OSError('Channel temporarily unavailable')]
        self.assertTrue(process_next())
        job.refresh_from_db()
        self.assertTrue(job.owner_delivered)
        self.assertFalse(job.channel_delivered)
        TelegramVideoJob.objects.filter(pk=job.pk).update(next_attempt=timezone.now())
        send.side_effect = None
        send.reset_mock()
        self.assertTrue(process_next())
        send.assert_called_once()
        self.assertEqual(send.call_args.args[1], '-100123')
        job.refresh_from_db()
        self.assertEqual(job.status, 'done')
