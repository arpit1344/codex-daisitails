"""Register the configured owner's upload bot without exposing its token."""
import re
from urllib.parse import urlsplit

from django.core.management.base import BaseCommand, CommandError

from videos.telegram import admin_id, bot_call, origin, token, webhook_secret


class Command(BaseCommand):
    help = 'Configure Telegram upload webhook using the host environment.'

    def handle(self, *args, **options):
        if not token() or not origin() or not admin_id():
            self.stdout.write('Telegram setup skipped: set token, admin ID and site origin.')
            return
        parsed = urlsplit(origin())
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username
                or parsed.password or parsed.path or parsed.query or parsed.fragment
                or not admin_id().isdigit()):
            raise CommandError('Set an HTTPS TELEGRAM_SITE_ORIGIN without a path and a numeric admin ID.')
        secret = webhook_secret()
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,256}', secret):
            raise CommandError('Invalid TELEGRAM_WEBHOOK_SECRET format.')
        target = origin() + '/telegram/webhook/'
        try:
            current = bot_call('getWebhookInfo') or {}
            if current.get('url') not in ('', target):
                raise CommandError('Bot already has another webhook. Remove it before configuring this host.')
            bot_call('setWebhook', url=target, secret_token=secret,
                     allowed_updates=['message'], drop_pending_updates=False)
        except OSError:
            raise CommandError('Telegram setup failed. Check the token and network, then retry.') from None
        self.stdout.write(self.style.SUCCESS('Telegram upload webhook configured.'))
