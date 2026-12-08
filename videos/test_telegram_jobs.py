import io
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

import imageio_ffmpeg
from PIL import Image
from django.test import TestCase, override_settings
from django.utils import timezone

from .models import TelegramVideoJob, Video
from .telegram_jobs import LIMIT, download, process_next


class ForwardUploadTests(TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        settings = override_settings(MEDIA_ROOT=self.directory.name)
        settings.enable()
        self.addCleanup(settings.disable)
        environment = patch.dict('os.environ', {
            'TELEGRAM_ADMIN_ID': '42', 'TELEGRAM_BOT_TOKEN': 'test-token',
            'TELEGRAM_SITE_ORIGIN': 'https://video.example', 'TELEGRAM_WEBHOOK_SECRET': 'test-secret',
        })
        environment.start()
        self.addCleanup(environment.stop)

    def send(self, owner=42, size=100):
        return self.client.post('/telegram/webhook/', {
            'update_id': 123, 'message': {'from': {'id': owner}, 'chat': {'type': 'private'},
                'caption': 'My forwarded video', 'video': {'file_id': 'file-123', 'file_size': size,
                    'duration': 1, 'file_name': 'clip.mp4'}},
        }, content_type='application/json', headers={'X-Telegram-Bot-Api-Secret-Token': 'test-secret'})

    @patch('videos.telegram_jobs.bot_call')
    def test_forward_is_queued_once_and_does_not_open_a_webpage(self, bot_call):
        self.assertEqual(self.send().status_code, 200)
        self.assertEqual(self.send().status_code, 200)
        self.assertEqual(TelegramVideoJob.objects.count(), 1)
        job = TelegramVideoJob.objects.get()
        self.assertEqual(job.title, 'My forwarded video')
        self.assertNotIn('reply_markup', bot_call.call_args.kwargs)
        bot_call.assert_called_once()

    @patch('videos.telegram_jobs.bot_call')
    def test_non_owner_and_large_files_never_start_a_download(self, bot_call):
        self.send(owner=7)
        bot_call.assert_not_called()
        self.send(size=LIMIT + 1)
        self.assertFalse(TelegramVideoJob.objects.exists())
        self.assertIn('20 MB', bot_call.call_args.kwargs['text'])

    def make_job(self):
        return TelegramVideoJob.objects.create(update_id=123, owner_id='42', file_id='file-123',
            file_size=100, filename='clip.mp4', title='New clip', duration=1)

    @patch('videos.telegram.bot_call')
    def test_preview_command_requeues_one_published_video_without_reupload(self, bot_call):
        video = Video.objects.create(title='Ready video', slug='telegram-' + 'c' * 32,
                                     file='videos/ready.mp4', is_published=True)
        from .telegram_jobs import enqueue_share
        job = enqueue_share(video)
        TelegramVideoJob.objects.filter(pk=job.pk).update(status='done', attempts=1)
        for _ in range(2):
            response = self.client.post('/telegram/webhook/', {'message': {
                'from': {'id': 42}, 'chat': {'type': 'private'},
                'text': '/preview https://video-tales.pages.dev' + video.get_absolute_url(),
            }}, content_type='application/json', headers={'X-Telegram-Bot-Api-Secret-Token': 'test-secret'})
            self.assertEqual(response.status_code, 200)
        job.refresh_from_db()
        self.assertEqual(job.status, 'queued')
        self.assertEqual(job.attempts, 0)
        self.assertEqual(TelegramVideoJob.objects.count(), 1)

    @patch('videos.telegram_jobs.urlopen')
    def test_real_video_frame_is_generated_and_published_with_main_site_link(self, wire):
        wire.return_value = io.BytesIO(b'{"ok":true,"result":{}}')
        fixture = Path(self.directory.name) / 'fixture.mp4'
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-loglevel', 'error',
            '-f', 'lavfi', '-i', 'color=c=blue:s=160x90:d=1', '-c:v', 'libx264', '-pix_fmt',
            'yuv420p', str(fixture)], check=True, timeout=20)
        job = self.make_job()
        with patch('videos.telegram_jobs.download', side_effect=lambda job, path: shutil.copyfile(fixture, path)):
            self.assertTrue(process_next())
        job.refresh_from_db()
        self.assertEqual(job.status, 'done')
        self.assertTrue(job.video.is_published)
        with job.video.thumbnail.open('rb') as thumbnail:
            with Image.open(thumbnail) as image:
                self.assertEqual(image.format, 'WEBP')
                self.assertGreater(image.width, 0)
        self.assertTrue(job.video.preview)
        request = wire.call_args.args[0]
        self.assertTrue(request.full_url.endswith('/sendVideo'))
        self.assertIn(b'https://video-tales.pages.dev/videos/telegram-', request.data)
        self.assertIn(b'filename="preview.mp4"', request.data)
        self.assertIn(b'Watch full video', request.data)
        self.assertFalse(process_next())
        self.assertEqual(Video.objects.count(), 1)

    @patch('videos.telegram_jobs.send_preview', side_effect=OSError('Delivery failed'))
    def test_message_delivery_retry_reuses_published_video(self, bot_call):
        job = self.make_job()
        video = Video.objects.create(title='Existing result', slug='telegram-' + job.pk.hex,
                                     file='videos/existing.mp4', is_published=True)
        job.video = video
        job.save()
        with patch('videos.telegram_jobs.create_video') as create:
            self.assertTrue(process_next())
            job.refresh_from_db()
            self.assertEqual(job.status, 'queued')
            TelegramVideoJob.objects.filter(pk=job.pk).update(next_attempt=timezone.now())
            bot_call.side_effect = None
            self.assertTrue(process_next())
            create.assert_not_called()
        job.refresh_from_db()
        self.assertEqual(job.status, 'done')
        self.assertEqual(Video.objects.count(), 1)

    @patch('videos.telegram_jobs.bot_call', return_value={'file_path': '../secret.mp4', 'file_size': 100})
    def test_download_rejects_unsafe_telegram_file_paths(self, bot_call):
        with self.assertRaises(ValueError), patch('videos.telegram_jobs.build_opener') as opener:
            download(self.make_job(), Path(self.directory.name) / 'clip.mp4')
        opener.assert_not_called()

    @patch('videos.telegram_jobs.bot_call')
    def test_local_api_enables_500_mb_queue_and_bounds_shared_file_paths(self, call):
        from .telegram_jobs import enqueue, forward_limit
        with tempfile.TemporaryDirectory() as shared, patch.dict('os.environ', {
            'TELEGRAM_API_BASE_URL': 'http://telegram-api:8081', 'TELEGRAM_LOCAL_FILE_ROOT': shared,
        }):
            self.assertEqual(forward_limit(), 500_000_000)
            enqueue({'update_id': 777}, {}, {'file_name': 'clip.mp4', 'file_id': 'large-file', 'file_size': 500_000_000})
            self.assertTrue(TelegramVideoJob.objects.filter(update_id=777).exists())
            sample = Path(shared) / 'clip.mp4'
            contents = b'\x00\x00\x00\x18ftypmp42'
            sample.write_bytes(contents)
            job = self.make_job()
            call.return_value = {'file_path': str(sample), 'file_size': len(contents)}
            destination = Path(self.directory.name) / 'download.mp4'
            download(job, destination)
            self.assertEqual(destination.read_bytes(), contents)
            outside = Path(self.directory.name) / 'outside.mp4'
            outside.write_bytes(contents)
            call.return_value = {'file_path': str(outside), 'file_size': len(contents)}
            with self.assertRaises(ValueError):
                download(job, destination)
