from unittest.mock import Mock, patch
from django.test import TestCase
from . import telegram_menu as menu
from .models import BotMenuState, HubLink, HubProfile, TelegramVideoJob


class TelegramMenuTests(TestCase):
    def setUp(self):
        env = patch.dict('os.environ', {'TELEGRAM_ADMIN_ID': '42', 'TELEGRAM_BOT_TOKEN': 'original-token',
            'TELEGRAM_SITE_ORIGIN': 'https://video.example', 'TELEGRAM_WEBHOOK_SECRET': 'secret'})
        env.start(); self.addCleanup(env.stop)
        api = patch('videos.telegram_menu.bot_call')
        self.api = api.start(); self.addCleanup(api.stop)

    def test_start_shows_persistent_feature_keyboard(self):
        self.client.post('/telegram/webhook/', {'message': {'from': {'id': 42},
            'chat': {'id': 42, 'type': 'private'}, 'text': '/start'}}, content_type='application/json',
            headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'})
        markup = self.api.call_args.kwargs['reply_markup']
        self.assertTrue(markup['is_persistent'])
        self.assertEqual(len(markup['keyboard']), 4)

    def test_guided_link_review_replay_and_stale_save(self):
        initial = HubLink.objects.count()
        menu.dispatch('add')
        menu.receive_text('My channel', update_id=1)
        menu.receive_text('My channel', update_id=1)  # Telegram retry must not become URL input.
        self.assertEqual(BotMenuState.objects.get().action, 'add_url')
        menu.receive_text('https://t.me/example', update_id=2)
        menu.receive_text('', skipped=True)
        state = BotMenuState.objects.get()
        self.assertEqual(HubLink.objects.count(), initial)
        menu.dispatch('save_link:wrong')
        self.assertEqual(HubLink.objects.count(), initial)
        action = 'save_link:' + state.data['nonce']
        menu.dispatch(action); menu.dispatch(action)
        self.assertEqual(HubLink.objects.count(), initial + 1)
        self.assertEqual(HubLink.objects.latest('pk').url, 'https://t.me/example')

    def test_bad_url_does_not_advance_form(self):
        menu.dispatch('add'); menu.receive_text('Title'); menu.receive_text('http://127.0.0.1/private')
        self.assertEqual(BotMenuState.objects.get().action, 'add_url')

    def test_owner_only_callbacks(self):
        menu.handle_callback({'id': 'x', 'from': {'id': 9}, 'data': 'm:add',
                              'message': {'chat': {'id': 9, 'type': 'private'}}})
        self.assertFalse(BotMenuState.objects.exists()); self.api.assert_not_called()
        menu.handle_callback({'id': 'x', 'from': {'id': 42}, 'data': 'm:add',
                              'message': {'chat': {'id': -100123, 'type': 'channel'}}})
        self.assertFalse(BotMenuState.objects.exists())

    def test_edit_visibility_and_cancel(self):
        link = HubLink.objects.create(title='Old', url='https://example.com')
        menu.dispatch(f'field:{link.pk}:title'); menu.receive_text('New')
        menu.dispatch(f'visible:{link.pk}:off'); menu.dispatch(f'visible:{link.pk}:off')
        link.refresh_from_db(); self.assertEqual(link.title, 'New'); self.assertFalse(link.is_active)
        HubProfile.objects.update_or_create(pk=1, defaults={'pending_photo_link': link})
        menu.dispatch('add'); menu.dispatch('cancel')
        self.assertFalse(BotMenuState.objects.exists())
        self.assertIsNone(HubProfile.objects.get(pk=1).pending_photo_link)

    def test_queued_title_and_native_commands(self):
        job = TelegramVideoJob.objects.create(owner_id='42', update_id=222, file_id='file', file_size=100, title='127')
        menu.dispatch('title:' + job.pk.hex); menu.receive_text('New video title')
        job.refresh_from_db(); self.assertEqual(job.title, 'New video title')
        invoke = Mock(); menu.configure_menu(call=invoke)
        self.assertEqual(invoke.call_args_list[0].kwargs['scope'], {'type': 'chat', 'chat_id': 42})
        self.assertEqual(invoke.call_args_list[1].args[0], 'setChatMenuButton')
