import os
from urllib.parse import urlsplit

from django.core.management.base import BaseCommand, CommandError
from videos import forward_bot as bot


class Command(BaseCommand):
    help = 'Register the independent forwarding bot using private environment settings.'

    def handle(self, *args, **options):
        if os.environ.get('FORWARD_BOT_HOST') == 'supabase':
            self.stdout.write('Forward bot managed by Supabase; Render webhook setup skipped.')
            return
        if not bot.token():
            self.stdout.write('Forward bot skipped: FORWARD_BOT_TOKEN is not configured.')
            return
        origin = os.environ.get('FORWARD_BOT_SITE_ORIGIN') or os.environ.get('TELEGRAM_SITE_ORIGIN', '')
        origin = origin.rstrip('/')
        parsed = urlsplit(origin)
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.path or parsed.query
                or parsed.fragment or parsed.username or parsed.password or not bot.owner_id().isdigit()):
            raise CommandError('Set an HTTPS backend origin and numeric FORWARD_BOT_ADMIN_ID (or TELEGRAM_ADMIN_ID).')
        target = origin + '/telegram/forward/webhook/'
        try:
            me = bot.call('getMe')
            expected = os.environ.get('FORWARD_BOT_USERNAME', 'VideoForwarbot').lstrip('@')
            if me.get('username', '').lower() != expected.lower():
                raise CommandError('Token belongs to a different bot. Check FORWARD_BOT_TOKEN / FORWARD_BOT_USERNAME.')
            current = bot.call('getWebhookInfo')
            if current.get('url') not in ('', target):
                raise CommandError('Another webhook is registered. Remove it explicitly before migrating this bot.')
            bot.call('setWebhook', url=target, secret_token=bot.secret(),
                     allowed_updates=['message', 'callback_query'], drop_pending_updates=False, max_connections=1)
            commands = [{'command': command, 'description': label} for command, label in [
                ('menu', 'Open scheduling controls'), ('start', 'Open menu'), ('queue', 'View pending posts'),
                ('pause', 'Pause posting'), ('resume', 'Resume posting'), ('cancel', 'Cancel input')]]
            bot.call('setMyCommands', commands=commands, scope={'type': 'chat', 'chat_id': int(bot.owner_id())})
            bot.call('setChatMenuButton', chat_id=int(bot.owner_id()), menu_button={'type': 'commands'})
        except OSError:
            raise CommandError('Forward bot setup failed. Check token/network and retry; no secret values are logged.') from None
        self.stdout.write(self.style.SUCCESS('Forward bot webhook and menu configured. Send /start privately.'))
