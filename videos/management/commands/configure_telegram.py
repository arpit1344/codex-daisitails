"""Register the configured owner's upload bot without exposing its token."""
import re
from urllib.parse import urlsplit

from django.core.management.base import BaseCommand, CommandError
from django.core.files.storage import storages
from botocore.exceptions import ClientError, BotoCoreError

from videos.telegram import admin_id, api_base, bot_call, origin, token, webhook_secret


class Command(BaseCommand):
    help = 'Configure Telegram upload webhook using the host environment.'

    def add_arguments(self, parser):
        parser.add_argument('--migrate-from-cloud', action='store_true', help='Explicitly log out from the hosted Bot API before registering this local server.')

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
            if options.get('migrate_from_cloud'):
                if api_base() == 'https://api.telegram.org':
                    raise CommandError('Configure the local API origin before migrating.')
                bot_call('logOut', _base='https://api.telegram.org')
            current = bot_call('getWebhookInfo') or {}
            if current.get('url') not in ('', target):
                raise CommandError('Bot already has another webhook. Remove it before configuring this host.')
            bot_call('setWebhook', url=target, secret_token=secret,
                     allowed_updates=['message', 'callback_query'], drop_pending_updates=False)
        except OSError:
            raise CommandError('Telegram setup failed. Check the token and network, then retry.') from None
        self.stdout.write(self.style.SUCCESS('Telegram upload webhook configured.'))
        try:
            from videos.telegram_menu import configure_menu
            configure_menu(call=bot_call)
            self.stdout.write('Telegram owner menu configured.')
        except OSError:
            self.stderr.write('Native Telegram menu could not be registered. Send /menu to show the in-chat buttons.')
        storage = storages['default']
        if not hasattr(storage, 'bucket'):
            return
        try:
            client = storage.bucket.meta.client
            try:
                rules = client.get_bucket_cors(Bucket=storage.bucket_name).get('CORSRules', [])
            except ClientError as error:
                if error.response['Error']['Code'] != 'NoSuchCORSConfiguration':
                    raise
                rules = []
            covered = any(
                ('*' in rule.get('AllowedOrigins', []) or origin() in rule.get('AllowedOrigins', []))
                and 'PUT' in rule.get('AllowedMethods', [])
                and any(header.lower() in ('*', 'content-type') for header in rule.get('AllowedHeaders', []))
                for rule in rules
            )
            if not covered:
                rules.append({'ID': 'video-tales-telegram-upload', 'AllowedOrigins': [origin()],
                              'AllowedMethods': ['PUT'], 'AllowedHeaders': ['Content-Type'], 'MaxAgeSeconds': 900})
                client.put_bucket_cors(Bucket=storage.bucket_name, CORSConfiguration={'CORSRules': rules})
            self.stdout.write('Telegram browser upload CORS configured.')
        except (ClientError, BotoCoreError):
            self.stderr.write('Upload CORS could not be configured automatically; allow PUT and Content-Type from the Telegram site origin in storage settings.')
