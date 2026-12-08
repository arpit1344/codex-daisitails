from unittest.mock import patch

from django.test import TestCase

from .models import TelegramVideoJob, Video


class TitleTests(TestCase):
    def setUp(self):
        env = patch.dict('os.environ', {'TELEGRAM_ADMIN_ID': '42', 'TELEGRAM_BOT_TOKEN': 'test',
            'TELEGRAM_WEBHOOK_SECRET': 'secret', 'TELEGRAM_SITE_ORIGIN': 'https://video.example'})
        env.start()
        self.addCleanup(env.stop)

    def send(self, message, update_id=1, owner=42):
        return self.client.post('/telegram/webhook/', {'update_id': update_id, 'message': {
            'chat': {'type': 'private'}, 'from': {'id': owner}, **message}}, content_type='application/json',
            headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'})

    @patch('videos.telegram_jobs.bot_call')
    def test_bulk_forwards_are_independent_and_numeric_names_get_friendly_titles(self, call):
        for index in range(3):
            call.return_value = {'message_id': 100 + index}
            response = self.send({'media_group_id': 'album', 'video': {
                'file_id': 'file-' + str(index), 'file_name': str(index) + '.mp4', 'file_size': 100}}, update_id=index)
            self.assertEqual(response.status_code, 200)
        self.assertEqual(TelegramVideoJob.objects.count(), 3)
        self.assertTrue(all(job.title.startswith('Video ') for job in TelegramVideoJob.objects.all()))
        self.assertEqual(TelegramVideoJob.objects.get(update_id=1).acknowledgement_message_id, 101)

    @patch('videos.telegram_titles.bot_call')
    def test_reply_title_changes_only_the_matching_job(self, call):
        one = TelegramVideoJob.objects.create(update_id=10, owner_id='42', file_id='one',
            filename='one.mp4', file_size=100, title='Old one', acknowledgement_message_id=55)
        two = TelegramVideoJob.objects.create(update_id=11, owner_id='42', file_id='two',
            filename='two.mp4', file_size=100, title='Old two', acknowledgement_message_id=56)
        self.send({'text': 'My chosen title', 'reply_to_message': {'message_id': 55}})
        one.refresh_from_db(); two.refresh_from_db()
        self.assertEqual(one.title, 'My chosen title')
        self.assertEqual(two.title, 'Old two')

    @patch('videos.telegram_titles.bot_call')
    def test_title_updates_published_video_and_saved_preview_caption(self, call):
        video = Video.objects.create(title='127', slug='telegram-' + 'a' * 32,
            file='video.mp4', is_published=True)
        job = TelegramVideoJob.objects.create(update_id=10, owner_id='42', file_id='one',
            filename='one.mp4', file_size=100, title='127', video=video,
            owner_delivered=True, owner_message_id=55)
        self.send({'text': '/title https://video-tales.pages.dev' + video.get_absolute_url() + ' My new title'})
        video.refresh_from_db(); job.refresh_from_db()
        self.assertEqual(video.title, 'My new title')
        self.assertEqual(job.title, 'My new title')
        self.assertEqual(call.call_args_list[0].args[0], 'editMessageCaption')
        self.assertIn('My new title', call.call_args_list[0].kwargs['caption'])

    @patch('videos.telegram_titles.bot_call')
    def test_non_owner_cannot_edit_titles(self, call):
        self.send({'text': '/title last Attacker'}, owner=7)
        call.assert_not_called()
