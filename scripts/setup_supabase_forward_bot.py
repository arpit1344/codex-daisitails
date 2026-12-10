"""Run locally after Supabase login/link/db push. Secrets are entered without echo."""
import argparse
from getpass import getpass
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def post(url, data, headers=None):
    request = Request(url, data=json.dumps(data).encode(),
                      headers={'Content-Type': 'application/json', **(headers or {})})
    with urlopen(request, timeout=40) as response:
        body = response.read()
        return json.loads(body) if body else None


def telegram(token, method, **data):
    result = post(f'https://api.telegram.org/bot{token}/{method}', data)
    if not result.get('ok'):
        raise RuntimeError('Telegram rejected setup. Check bot identity/owner ID.')
    return result['result']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-ref', required=True)
    parser.add_argument('--move-from-render', action='store_true', help='Explicitly move an existing Render webhook.')
    parser.add_argument('--configure-only', action='store_true', help='Skip deployment when both functions are already deployed.')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9]{20}', args.project_ref):
        raise RuntimeError('Use the 20-character project reference from Supabase settings.')
    cli = shutil.which('npx.cmd' if os.name == 'nt' else 'npx')
    if not cli:
        raise RuntimeError('Install Node.js/npm first, then run npx supabase login and link/db push.')
    token = getpass('New @VideoForwarbot BotFather token (hidden): ').strip()
    owner = input('Your numeric Telegram owner ID (same TELEGRAM_ADMIN_ID as Render): ').strip()
    if not re.fullmatch(r'\d+:[A-Za-z0-9_-]+', token) or not owner.isdigit():
        raise RuntimeError('Invalid bot token / numeric owner ID.')
    project_url = f'https://{args.project_ref}.supabase.co'
    target = project_url + '/functions/v1/forward-webhook'
    me = telegram(token, 'getMe')
    if me.get('username', '').lower() != 'videoforwarbot':
        raise RuntimeError('This token is not for @VideoForwarbot. Upload bot token must remain unchanged.')
    if str(me.get('id')) == owner:
        raise RuntimeError('Owner ID is the bot ID. Enter your personal Telegram user ID, not the token prefix or bot ID.')
    current = telegram(token, 'getWebhookInfo').get('url', '')
    render_url = 'https://video-tales.onrender.com/telegram/forward/webhook/'
    if current not in ('', target) and not (args.move_from_render and current == render_url):
        raise RuntimeError('Another webhook exists. For the known Render bot, disable FORWARD_BOT_HOST there and use --move-from-render.')
    webhook_secret, cron_secret = secrets.token_hex(32), secrets.token_hex(32)
    root = Path(__file__).resolve().parents[1]

    def run(*arguments):
        result = subprocess.run([cli, '--yes', 'supabase@3.5.0', *arguments, '--yes'], cwd=root,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode:
            raise RuntimeError('Supabase CLI step failed: ' + arguments[0] + '. Check CLI login, project access and migrations. Secret-bearing output suppressed.')

    # No tokens in process arguments or git. Temporary file always removed, including CLI failures.
    descriptor, name = tempfile.mkstemp(prefix='forward-bot-', suffix='.env')
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as file:
            file.write(f'FORWARD_BOT_TOKEN={token}\nFORWARD_BOT_ADMIN_ID={owner}\n'
                       f'FORWARD_WEBHOOK_SECRET={webhook_secret}\nFORWARD_CRON_SECRET={cron_secret}\n')
        run('secrets', 'set', '--env-file', name, '--project-ref', args.project_ref)
    finally:
        Path(name).unlink(missing_ok=True)
    if not args.configure_only:
        print('Project secrets saved. Deploying the two Edge Functions...')
        run('functions', 'deploy', 'forward-webhook', '--project-ref', args.project_ref)
        run('functions', 'deploy', 'forward-tick', '--project-ref', args.project_ref)
    # The authenticated CLI initializes Vault privately; no service-role key needs to be copied.
    descriptor, name = tempfile.mkstemp(prefix='forward-scheduler-', suffix='.sql')
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as file:
            # All interpolated values are constrained above to numeric IDs, fixed origins and hex secrets.
            file.write(f"select public.fb_install_scheduler('{project_url}','{cron_secret}');\n"
                       f"insert into public.fb_settings(owner_id) values('{owner}') on conflict do nothing;\n")
        run('db', 'query', '--remote=' + args.project_ref, '--file', name)
    finally:
        Path(name).unlink(missing_ok=True)
    post(project_url + '/functions/v1/forward-tick', {}, {'X-Forward-Cron-Secret': cron_secret})
    telegram(token, 'setWebhook', url=target, secret_token=webhook_secret,
             allowed_updates=['message', 'callback_query'], max_connections=1, drop_pending_updates=False)
    commands = [{'command': c, 'description': label} for c, label in [
        ('menu', 'Open scheduling controls'), ('start', 'Open menu'), ('queue', 'View pending posts'),
        ('pause', 'Pause posting'), ('resume', 'Resume posting'), ('cancel', 'Cancel input')]]
    try:
        telegram(token, 'setMyCommands', commands=commands, scope={'type': 'chat', 'chat_id': int(owner)})
        telegram(token, 'setChatMenuButton', chat_id=int(owner), menu_button={'type': 'commands'})
    except HTTPError as error:
        if error.code != 400:
            raise RuntimeError(f'Telegram native menu setup failed (HTTP {error.code}). Webhook may already be configured.') from None
        print('Webhook configured. Open @VideoForwarbot privately and press Start; its menu will register after your first message.')
    if telegram(token, 'getWebhookInfo').get('url') != target:
        raise RuntimeError('Webhook verification failed. Re-run setup.')
    print('Supabase webhook, scheduler and owner menu configured. Open @VideoForwarbot and send /start.')
    print('Check Connect channel, interval and queue before Start. Existing Render queue is not automatically migrated.')


if __name__ == '__main__':
    try:
        main()
    except (HTTPError, URLError, TimeoutError):
        print('Setup request failed. Check project migrations/credentials and network. No credentials were printed.')
        raise SystemExit(1) from None
    except RuntimeError as error:
        print(str(error))
        raise SystemExit(1) from None
