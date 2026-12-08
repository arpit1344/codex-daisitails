"""Owner-controlled connection to one destination Telegram channel."""
import re

from .models import TelegramDestination
from .telegram import admin_id, bot_call


def destination():
    return TelegramDestination.objects.filter(owner_id=admin_id()).values_list('chat_id', flat=True).first() or ''


def connect(target):
    if not re.fullmatch(r'-100\d+|@[A-Za-z0-9_]{5,}', str(target)):
        raise ValueError('Use a channel ID beginning -100 or forward a channel message after /connect.')
    chat = bot_call('getChat', chat_id=target)
    if chat.get('type') != 'channel':
        raise ValueError('The destination must be a channel.')
    me = bot_call('getMe')
    bot_id = me.get('id') or me.get('user', {}).get('id')
    if not bot_id:
        raise ValueError('Could not verify the bot identity.')
    member = bot_call('getChatMember', chat_id=chat['id'], user_id=bot_id)
    if member.get('status') != 'administrator' or not member.get('can_post_messages'):
        raise ValueError('Add the bot as channel admin and enable Post Messages first.')
    TelegramDestination.objects.update_or_create(owner_id=admin_id(), defaults={
        'chat_id': str(chat['id']), 'title': chat.get('title', '')[:255], 'awaiting_forward': False,
    })
    return chat.get('title') or str(chat['id'])


def handle(message):
    text = message.get('text') or ''
    command = text.split(maxsplit=1)[0].split('@')[0] if text else ''
    if command == '/disconnect':
        TelegramDestination.objects.filter(owner_id=admin_id()).update(chat_id='', title='', awaiting_forward=False)
        bot_call('sendMessage', chat_id=admin_id(), text='Channel disconnected. Future uploads will be sent only to you.')
        return True
    if command == '/channel':
        setting = TelegramDestination.objects.filter(owner_id=admin_id()).first()
        bot_call('sendMessage', chat_id=admin_id(), text=(f'Connected: {setting.title} ({setting.chat_id})' if setting and setting.chat_id else 'No channel connected. Use /connect.'))
        return True
    setting = TelegramDestination.objects.filter(owner_id=admin_id()).first()
    target = None
    if command == '/connect':
        parts = text.split(maxsplit=1)
        if len(parts) == 1:
            TelegramDestination.objects.update_or_create(owner_id=admin_id(), defaults={'awaiting_forward': True})
            bot_call('sendMessage', chat_id=admin_id(), text='Make this bot an admin of your private channel with Post Messages enabled, then forward one message from that channel here. Or send /connect -100CHANNEL_ID. Future upload previews will be posted there automatically.')
            return True
        target = parts[1].strip()
    elif setting and setting.awaiting_forward:
        forwarded = message.get('forward_origin', {})
        if forwarded.get('type') == 'channel':
            target = forwarded.get('chat', {}).get('id')
    if target is None:
        return False
    try:
        title = connect(target)
        result = f'Connected to {title}. Future uploads will be sent to you and this channel. Use /disconnect to stop.'
    except (ValueError, OSError) as error:
        result = str(error) if isinstance(error, ValueError) else 'Could not connect. Check the channel ID and bot admin/Post Messages permission.'
    bot_call('sendMessage', chat_id=admin_id(), text=result)
    return True
