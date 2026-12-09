"""Separate owner-only link scheduling bot; all state lives in PostgreSQL."""
import hashlib
import hmac
import json
import os
import re
from datetime import timedelta
from zoneinfo import ZoneInfo
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import ForwardPost, ForwardSchedule


def owner_id():
    return os.environ.get('FORWARD_BOT_ADMIN_ID') or os.environ.get('TELEGRAM_ADMIN_ID', '')


def token():
    return os.environ.get('FORWARD_BOT_TOKEN', '')


def secret():
    return salted_hmac('forward-bot-webhook', token(), algorithm='sha256').hexdigest()


def call(method, **data):
    request = Request(f'https://api.telegram.org/bot{token()}/{method}',
                      data=json.dumps(data).encode(), headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=15) as response:
        result = json.load(response)
    if not result.get('ok'):
        raise OSError('Telegram request failed')
    return result['result']


def button(label, action):
    return {'text': label, 'callback_data': 'f:' + action}


def tell(text, rows=None):
    call('sendMessage', chat_id=owner_id(), text=text, link_preview_options={'is_disabled': True},
         reply_markup={'inline_keyboard': (rows or []) + [[button('Main menu', 'menu')]]})


def menu(setting):
    counts = {status: ForwardPost.objects.filter(owner=setting, status=status).count()
              for status in ('queued', 'sent', 'uncertain', 'failed')}
    due = setting.next_due.astimezone(ZoneInfo('Asia/Kolkata')).strftime('%d %b %H:%M IST')
    tell(f'VideoForwarbot\nChannel: {setting.channel_title or "Not connected"}\n'
         f'{"PAUSED" if setting.paused else "RUNNING"} | Every {setting.interval_minutes} minutes\n'
         f'Pending: {counts["queued"]} | Sent: {counts["sent"]}\n'
         f'Needs review: {counts["uncertain"] + counts["failed"]}\n'
         f'Next slot: {due}\n\nForward link messages here. One message = one scheduled post. '
         'Photos/captions stay together; album messages are separate posts.', [
        [button('Connect channel', 'connect'), button('Change interval', 'interval')],
        [button('Start / Resume', 'start'), button('Pause', 'pause')],
        [button('View queue', 'queue:0'), button('Failed / uncertain', 'review')],
        [button('Clear pending queue', 'clear'), button('Disconnect', 'disconnect')],
    ])


def connect(setting, target):
    if not re.fullmatch(r'-100\d+|@[A-Za-z0-9_]{5,}', str(target)):
        raise ValueError('Send a -100... channel ID or forward a channel post. Invite links cannot identify a private channel.')
    chat = call('getChat', chat_id=target)
    if chat.get('type') != 'channel':
        raise ValueError('Choose a channel.')
    me = call('getMe')
    member = call('getChatMember', chat_id=chat['id'], user_id=me['id'])
    if member.get('status') != 'administrator' or not member.get('can_post_messages'):
        raise ValueError('Give this bot channel admin and Post Messages permission first.')
    setting.channel_id = str(chat['id'])
    setting.channel_title = chat.get('title', '')[:255]
    setting.pending_action = ''
    setting.paused = True
    setting.save(update_fields=['channel_id', 'channel_title', 'pending_action', 'paused'])
    tell('Channel connected. Posting is paused: check the queue and interval, then tap Start.')


def dispatch(setting, action):
    if action not in ('connect', 'interval') and not action.startswith('minutes:'):
        setting.pending_action = ''
        setting.save(update_fields=['pending_action'])
    if action in ('menu', 'cancel'):
        setting.pending_action = ''; setting.save(update_fields=['pending_action']); menu(setting)
    elif action == 'connect':
        setting.pending_action = 'channel'; setting.save(update_fields=['pending_action'])
        tell('Forward one channel post, or send its -100... ID / public @username.', [[button('Cancel', 'cancel')]])
    elif action == 'interval':
        setting.pending_action = 'interval'; setting.save(update_fields=['pending_action'])
        tell('Choose an interval or send minutes (1–10080). This resets the next slot.', [
            [button('30 minutes', 'minutes:30'), button('1 hour', 'minutes:60'), button('2 hours', 'minutes:120')]])
    elif action.startswith('minutes:'):
        minutes = int(action.split(':')[1])
        if not 1 <= minutes <= 10080: raise ValueError('Choose 1–10080 minutes.')
        setting.interval_minutes = minutes; setting.pending_action = ''
        setting.next_due = timezone.now() + timedelta(minutes=minutes)
        setting.save(update_fields=['interval_minutes', 'pending_action', 'next_due']); menu(setting)
    elif action == 'start':
        if not setting.channel_id: raise ValueError('Connect your channel first.')
        if setting.paused:
            setting.paused = False
            setting.next_due = timezone.now() + timedelta(minutes=setting.interval_minutes)
            setting.save(update_fields=['paused', 'next_due'])
        menu(setting)
    elif action in ('pause', 'disconnect'):
        setting.paused = True
        if action == 'disconnect': setting.channel_id = ''; setting.channel_title = ''
        setting.save(update_fields=['paused', 'channel_id', 'channel_title']); menu(setting)
    elif action.startswith('queue:') or action == 'review':
        page = max(0, int(action.split(':')[1])) if ':' in action else 0
        statuses = ['queued'] if action != 'review' else ['failed', 'uncertain']
        posts = list(ForwardPost.objects.filter(owner=setting, status__in=statuses)[page * 10:page * 10 + 11])
        rows = [[button(f'#{post.pk} {post.summary[:35]}', f'post:{post.pk}')] for post in posts[:10]]
        if page: rows.append([button('Previous', f'queue:{page - 1}')])
        if len(posts) > 10: rows.append([button('Next', f'queue:{page + 1}')])
        tell('Select a post to remove/retry it.' if posts else 'No posts here.', rows)
    elif action.startswith('post:'):
        post = ForwardPost.objects.get(pk=int(action.split(':')[1]), owner=setting)
        rows = [[button('Remove from queue', f'remove:{post.pk}')]] if post.status == 'queued' else []
        if post.status in ('failed', 'uncertain'):
            rows = [[button('I checked channel — retry', f'retry:{post.pk}'), button('Discard', f'remove:{post.pk}')]]
        tell(f'#{post.pk}: {post.summary}\nStatus: {post.status}\n'
             'Check your channel before retrying an uncertain post: it may already be delivered.', rows)
    elif action.startswith('remove:'):
        ForwardPost.objects.filter(pk=int(action.split(':')[1]), owner=setting,
                                   status__in=['queued', 'failed', 'uncertain']).update(status='cancelled')
        tell('Post removed.')
    elif action.startswith('retry:'):
        ForwardPost.objects.filter(pk=int(action.split(':')[1]), owner=setting,
                                   status__in=['failed', 'uncertain']).update(status='queued')
        tell('Post queued again. Use Start if posting is paused.')
    elif action == 'clear':
        tell('Remove all pending posts? Sent history stays saved.', [[button('Yes, clear pending', 'clear_yes'), button('Cancel', 'cancel')]])
    elif action == 'clear_yes':
        ForwardPost.objects.filter(owner=setting, status='queued').update(status='cancelled')
        tell('Pending queue cleared.')


def urls(message):
    text = message.get('text') or message.get('caption') or ''
    links = re.findall(r'https?://[^\s<>]+', text)
    for entity in message.get('entities', []) + message.get('caption_entities', []):
        if entity.get('type') == 'text_link' and entity.get('url'):
            links.append(entity['url'])
    return sorted(set(link.rstrip('.,;!') for link in links))


@csrf_exempt
@require_POST
def webhook(request):
    if os.environ.get('FORWARD_BOT_HOST') == 'supabase':
        return JsonResponse({}, status=410)
    supplied = request.headers.get('X-Telegram-Bot-Api-Secret-Token', '')
    if not token() or not owner_id().isdigit() or not hmac.compare_digest(secret(), supplied):
        return JsonResponse({}, status=403)
    try:
        update = json.loads(request.body)
        if not isinstance(update, dict): raise ValueError()
    except (ValueError, TypeError):
        return JsonResponse({}, status=400)
    query = update.get('callback_query')
    message = (query.get('message') or {}) if isinstance(query, dict) else update.get('message', {})
    sender = query.get('from', {}) if isinstance(query, dict) else message.get('from', {})
    if (str(sender.get('id')) != owner_id() or message.get('chat', {}).get('type') != 'private'
            or str(message.get('chat', {}).get('id')) != owner_id()):
        return JsonResponse({'ok': True})
    setting, _ = ForwardSchedule.objects.get_or_create(owner_id=owner_id())
    try:
        if query:
            call('answerCallbackQuery', callback_query_id=query['id'])
            action = query.get('data', '')
            if action.startswith('f:'): dispatch(setting, action[2:])
        else:
            text = (message.get('text') or '').strip()
            commands = {'/start': 'menu', '/menu': 'menu', '/pause': 'pause', '/resume': 'start', '/queue': 'queue:0', '/cancel': 'cancel'}
            if text in commands: dispatch(setting, commands[text])
            elif setting.pending_action == 'channel':
                forwarded = message.get('forward_origin', {})
                target = forwarded.get('chat', {}).get('id') if forwarded.get('type') == 'channel' else text
                connect(setting, target)
            elif setting.pending_action == 'interval': dispatch(setting, 'minutes:' + text)
            elif message.get('has_protected_content'):
                tell('This message is protected and cannot be copied.')
            elif urls(message) and isinstance(message.get('message_id'), int):
                links = urls(message)
                fingerprint = hashlib.sha256('\n'.join(links).encode()).hexdigest()
                with transaction.atomic():
                    ForwardSchedule.objects.select_for_update().get(pk=setting.pk)
                    exists = ForwardPost.objects.filter(owner=setting, fingerprint=fingerprint).exclude(status='cancelled').exists()
                    if not exists:
                        ForwardPost.objects.get_or_create(owner=setting, source_message_id=message['message_id'], defaults={
                            'fingerprint': fingerprint, 'summary': (message.get('text') or message.get('caption') or links[0])[:160]})
                # Bulk forwarding must not create one outgoing reply per input message.
                count = ForwardPost.objects.filter(owner=setting, status='queued').count()
                if not exists and (count == 1 or count % 10 == 0):
                    try:
                        tell(f'Queue: {count} pending. Use View queue to check. Posting starts only after Start.')
                    except OSError:
                        pass  # Accepted durably; do not make Telegram redeliver just for an acknowledgement.
            else: menu(setting)
    except ValueError as error:
        tell(str(error) if not action_is_integer_error(error) else 'Send a valid number or use Menu.')
    except ForwardPost.DoesNotExist:
        tell('That post no longer exists.')
    except OSError:
        return JsonResponse({}, status=502)  # Never expose token-bearing HTTP exception text.
    return JsonResponse({'ok': True})


def action_is_integer_error(error):
    return str(error).startswith('invalid literal for int()')


def process_next():
    if os.environ.get('FORWARD_BOT_HOST') == 'supabase': return False
    if not token() or not owner_id().isdigit(): return False
    now = timezone.now()
    # A crash after Telegram accepts a copy must not automatically send a duplicate.
    ForwardPost.objects.filter(owner_id=owner_id(), status='sending', claimed_at__lt=now - timedelta(minutes=5)).update(status='uncertain')
    with transaction.atomic():
        setting = ForwardSchedule.objects.select_for_update().filter(owner_id=owner_id()).first()
        if not setting or setting.paused or not setting.channel_id or setting.next_due > now: return False
        post = ForwardPost.objects.filter(owner=setting, status='queued').first()
        if not post: return False
        post.status = 'sending'; post.claimed_at = now; post.destination_id = setting.channel_id
        post.save(update_fields=['status', 'claimed_at', 'destination_id'])
        setting.next_due = now + timedelta(minutes=setting.interval_minutes)
        setting.save(update_fields=['next_due'])  # No catch-up burst after downtime.
    try:
        result = call('copyMessage', chat_id=post.destination_id, from_chat_id=owner_id(), message_id=post.source_message_id)
        if not isinstance(result, dict) or not isinstance(result.get('message_id'), int):
            raise OSError('Delivery acknowledgement missing')
    except HTTPError as error:
        ForwardPost.objects.filter(pk=post.pk).update(status='failed' if 400 <= error.code < 500 else 'uncertain')
    except OSError:
        ForwardPost.objects.filter(pk=post.pk).update(status='uncertain')
    else:
        ForwardPost.objects.filter(pk=post.pk).update(status='sent', sent_at=timezone.now(), sent_message_id=result['message_id'])
    return True
