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

    @patch('videos.telegram_jobs.bot_call')
    def test_real_video_frame_is_generated_and_published_with_main_site_link(self, bot_call):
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
        self.assertIn('https://video-tales.pages.dev/videos/telegram-', bot_call.call_args.kwargs['text'])
        self.assertFalse(process_next())
        self.assertEqual(Video.objects.count(), 1)

    @patch('videos.telegram_jobs.bot_call', side_effect=OSError('Delivery failed'))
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
