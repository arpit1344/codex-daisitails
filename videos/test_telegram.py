import hashlib
import hmac
import io
import json
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import urlencode

from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.core.management import call_command, CommandError

from .models import Video


class TelegramUploadTests(TestCase):
    def setUp(self):
        environment = patch.dict('os.environ', {
            'TELEGRAM_ADMIN_ID': '42', 'TELEGRAM_BOT_TOKEN': 'test-token',
            'TELEGRAM_SITE_ORIGIN': 'https://video.example',
            'TELEGRAM_WEBHOOK_SECRET': 'test-secret',
        })
        environment.start()
        self.addCleanup(environment.stop)

    def signed_user(self, user_id):
        fields = {'auth_date': str(int(time.time())), 'user': json.dumps({'id': user_id})}
        key = hmac.digest(b'WebAppData', b'test-token', 'sha256')
        data = '\n'.join(f'{name}={value}' for name, value in sorted(fields.items()))
        fields['hash'] = hmac.new(key, data.encode(), hashlib.sha256).hexdigest()
        return urlencode(fields)

    @patch('videos.management.commands.configure_telegram.bot_call')
    def test_setup_preserves_another_webhook(self, bot_call):
        bot_call.return_value = {'url': 'https://another.example/webhook/'}
        with self.assertRaises(CommandError):
            call_command('configure_telegram', stdout=io.StringIO())
        bot_call.assert_called_once_with('getWebhookInfo')

    @patch('videos.management.commands.configure_telegram.bot_call')
    def test_setup_registers_matching_secret_without_dropping_updates(self, bot_call):
        bot_call.return_value = {'url': ''}
        call_command('configure_telegram', stdout=io.StringIO())
        bot_call.assert_any_call('setWebhook', url='https://video.example/telegram/webhook/',
                                secret_token='test-secret', allowed_updates=['message', 'callback_query'],
                                drop_pending_updates=False)

    @patch('videos.management.commands.configure_telegram.bot_call', return_value={'url': ''})
    def test_setup_adds_upload_cors_without_removing_existing_origins(self, bot_call):
        s3 = Mock()
        original = {'AllowedOrigins': ['https://other.example'], 'AllowedMethods': ['GET']}
        s3.get_bucket_cors.return_value = {'CORSRules': [original]}
        storage = SimpleNamespace(bucket=SimpleNamespace(meta=SimpleNamespace(client=s3)), bucket_name='uploads')
        with patch('videos.management.commands.configure_telegram.storages', {'default': storage}):
            call_command('configure_telegram', stdout=io.StringIO())
        rules = s3.put_bucket_cors.call_args.kwargs['CORSConfiguration']['CORSRules']
        self.assertEqual(rules[0], original)
        self.assertEqual(rules[1]['AllowedOrigins'], ['https://video.example'])
        self.assertEqual(rules[1]['AllowedMethods'], ['PUT'])

    def test_fallback_secret_is_stable_and_accepts_authenticated_webhook(self):
        from .telegram import webhook_secret
        with patch.dict('os.environ', {'TELEGRAM_WEBHOOK_SECRET': ''}):
            secret = webhook_secret()
            self.assertEqual(secret, webhook_secret())
            response = self.client.post('/telegram/webhook/', {}, content_type='application/json',
                                       headers={'X-Telegram-Bot-Api-Secret-Token': secret})
            self.assertEqual(response.status_code, 200)

    def test_signed_non_owner_cannot_upload(self):
        response = self.client.post('/telegram/upload/action/', {'init_data': self.signed_user(7)})
        self.assertEqual(response.status_code, 403)

    def test_upload_over_500_mb_is_rejected_before_signing_storage_url(self):
        s3 = Mock()
        storage = SimpleNamespace(bucket=SimpleNamespace(meta=SimpleNamespace(client=s3)),
                                  bucket_name='uploads', location='video-tales')
        with patch('videos.telegram.storages', {'default': storage}):
            response = self.client.post('/telegram/upload/action/', {
                'init_data': self.signed_user(42), 'action': 'start', 'title': 'Too large',
                'filename': 'video.mp4', 'size': 500_000_001,
            })
        self.assertEqual(response.status_code, 400)
        s3.generate_presigned_url.assert_not_called()

    @patch('videos.telegram.bot_call')
    def test_webhook_only_offers_upload_to_owner(self, bot_call):
        body = {'message': {'from': {'id': 42}, 'chat': {'type': 'private'}, 'text': '/start'}}
        url = '/telegram/webhook/'
        self.assertEqual(self.client.post(url, body, content_type='application/json').status_code, 403)
        response = self.client.post(url, body, content_type='application/json',
                                    headers={'X-Telegram-Bot-Api-Secret-Token': 'test-secret'})
        self.assertEqual(response.status_code, 200)
        bot_call.assert_called_once()
        self.assertEqual(bot_call.call_args.kwargs['chat_id'], '42')

    @patch('videos.telegram.bot_call')
    def test_large_upload_becomes_private_draft_then_public_watch_link(self, bot_call):
        s3 = Mock()
        s3.generate_presigned_url.return_value = 'https://storage.example/put'
        size = 500_000_000
        s3.head_object.return_value = {'ContentLength': size, 'ETag': '"etag"'}
        s3.get_object.return_value = {'Body': io.BytesIO(b'\x00\x00\x00\x18ftypmp42')}
        storage = SimpleNamespace(bucket=SimpleNamespace(meta=SimpleNamespace(client=s3)),
                                  bucket_name='uploads', location='video-tales')
        url = '/telegram/upload/action/'
        data = {'init_data': self.signed_user(42)}
        image = io.BytesIO()
        Image.new('RGB', (4, 4)).save(image, 'PNG')
        with self.captureOnCommitCallbacks(execute=True), patch('videos.telegram.storages', {'default': storage}):
            start = self.client.post(url, {**data, 'action': 'start', 'title': 'My video',
                                           'filename': 'large.mp4', 'size': size})
            self.assertEqual(start.status_code, 200)
            data['ticket'] = start.json()['ticket']
            draft = self.client.post(url, {**data, 'action': 'finish',
                                           'thumbnail': SimpleUploadedFile('cover.png', image.getvalue())})
            self.assertEqual(draft.status_code, 200)
            video = Video.objects.get()
            self.addCleanup(video.thumbnail.delete, save=False)
            self.assertEqual(self.client.get(video.get_absolute_url()).status_code, 404)
            self.assertEqual(self.client.post(url, {**data, 'action': 'finish'}).status_code, 200)
            self.assertEqual(Video.objects.count(), 1)
            publish = self.client.post(url, {**data, 'action': 'publish'})
            self.assertEqual(publish.status_code, 200)
        self.assertEqual(self.client.get(video.get_absolute_url()).status_code, 200)
        self.assertEqual(publish.json()['link'], 'https://video-tales.pages.dev' + video.get_absolute_url())
        s3.copy_object.assert_called_once()
        bot_call.assert_not_called()
        from .models import TelegramVideoJob
        self.assertEqual(TelegramVideoJob.objects.get().video, video)
