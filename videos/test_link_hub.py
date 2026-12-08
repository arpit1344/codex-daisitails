import io
import tempfile
from unittest.mock import patch

from PIL import Image
from django.test import TestCase, override_settings

from .models import HubLink, HubProfile
from .telegram_links import checked_url, photo_file


class LinkHubTests(TestCase):
    def setUp(self):
        HubLink.objects.all().delete()
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        storage = override_settings(MEDIA_ROOT=self.media.name)
        storage.enable(); self.addCleanup(storage.disable)
        env = patch.dict('os.environ', {'TELEGRAM_ADMIN_ID': '42', 'TELEGRAM_BOT_TOKEN': 'test',
            'TELEGRAM_WEBHOOK_SECRET': 'secret', 'TELEGRAM_SITE_ORIGIN': 'https://video.example'})
        env.start(); self.addCleanup(env.stop)

    def send(self, text, update_id=100, owner=42, **extra):
        return self.client.post('/telegram/webhook/', {'update_id': update_id, 'message': {
            'from': {'id': owner}, 'chat': {'type': 'private'}, 'text': text, **extra}},
            content_type='application/json', headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'})

    @patch('videos.telegram_links.bot_call')
    def test_only_owner_can_add_and_repeated_webhook_does_not_duplicate(self, call):
        text = '/addlink My channel | https://t.me/testchannel | Join our updates'
        self.send(text, owner=7)
        self.assertFalse(HubLink.objects.exists())
        self.send(text); self.send(text)
        self.assertEqual(HubLink.objects.count(), 1)
        data = self.client.get('/public/links/').json()
        self.assertEqual(data['links'][0]['title'], 'My channel')
        self.assertNotIn('source_update_id', data['links'][0])

    @patch('videos.telegram_links.bot_call')
    def test_edit_hide_restore_and_order_are_reflected_publicly(self, call):
        one = HubLink.objects.create(title='One', url='https://example.com/one', position=10)
        two = HubLink.objects.create(title='Two', url='https://example.com/two', position=20)
        self.send(f'/editlink {one.pk} Changed | https://example.com/new | New description')
        self.send(f'/movelink {two.pk} 1', update_id=101)
        links = self.client.get('/public/links/').json()['links']
        self.assertEqual([link['id'] for link in links], [two.pk, one.pk])
        self.assertEqual(links[1]['title'], 'Changed')
        self.send(f'/removelink {one.pk}', update_id=102)
        self.assertEqual(len(self.client.get('/public/links/').json()['links']), 1)
        self.send(f'/showlink {one.pk}', update_id=103)
        self.assertEqual(len(self.client.get('/public/links/').json()['links']), 2)

    @patch('videos.telegram_links.bot_call')
    def test_photo_prompt_updates_selected_card_and_profile_settings(self, call):
        link = HubLink.objects.create(title='Channel', url='https://t.me/channel')
        self.send(f'/linkphoto {link.pk}')
        output = io.BytesIO(); Image.new('RGB', (8, 8), 'blue').save(output, 'JPEG')
        call.return_value = {'file_path': 'photos/file_1.jpg'}
        with patch('videos.telegram_links.build_opener') as opener:
            opener.return_value.open.return_value = io.BytesIO(output.getvalue())
            self.send('', update_id=101, photo=[{'file_id': 'photo', 'file_size': len(output.getvalue())}])
        link.refresh_from_db()
        self.assertTrue(link.image.name.endswith('.webp'))
        self.assertIsNone(HubProfile.objects.get(pk=1).pending_photo_link_id)
        self.send('/hubtitle My channels', update_id=102)
        self.send('/hubads off', update_id=103)
        data = self.client.get('/public/links/').json()
        self.assertEqual(data['title'], 'My channels')
        self.assertFalse(data['ads_enabled'])

    def test_rejects_script_and_private_urls(self):
        for url in ('javascript:alert(1)', 'https://localhost/', 'http://127.0.0.1/', 'https://user:pass@example.com/'):
            with self.assertRaises(Exception):
                checked_url(url)
        self.assertEqual(checked_url('t.me/channel'), 'https://t.me/channel')

    def test_link_page_has_no_popunder_or_public_admin_link(self):
        html = self.client.get('/links/').content.decode()
        self.assertIn('id="hub-links"', html)
        self.assertNotIn('jp.php', html)
        self.assertNotIn('Admin login', html)
