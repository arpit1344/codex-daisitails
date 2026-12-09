"""Private owner menu and durable guided input flows."""
from datetime import timedelta
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import BotMenuState, HubLink, HubProfile, TelegramDestination, TelegramVideoJob, Video
from .telegram import admin_id, origin


def bot_call(*args, **kwargs):
    from .telegram import bot_call as invoke
    return invoke(*args, **kwargs)

ROOT = [['🎬 Videos', '🔗 Links'], ['📣 Channel', '📊 Dashboard'], ['⚙️ Page settings', '🔐 Reset password'], ['🏠 Menu', '❌ Cancel']]
LABELS = {'🎬 Videos': 'videos', '🔗 Links': 'links', '📣 Channel': 'channel', '📊 Dashboard': 'dashboard',
          '⚙️ Page settings': 'profile', '🔐 Reset password': 'reset', '🏠 Menu': 'root', '❌ Cancel': 'cancel'}


def button(text, action):
    return {'text': text, 'callback_data': 'm:' + action}


def show(text, rows):
    bot_call('sendMessage', chat_id=admin_id(), text=text,
             reply_markup={'inline_keyboard': rows + [[button('🏠 Main menu', 'root')]]},
             link_preview_options={'is_disabled': True})


def clear():
    BotMenuState.objects.filter(owner_id=admin_id()).delete()
    HubProfile.objects.filter(pk=1).update(pending_photo_link=None, pending_profile_photo=False)
    TelegramDestination.objects.filter(owner_id=admin_id()).update(awaiting_forward=False)


def prompt(action, text, data=None, skip=False):
    BotMenuState.objects.update_or_create(owner_id=admin_id(), defaults={'action': action, 'data': data or {}})
    rows = [[button('Skip / leave empty', 'skip')]] if skip else []
    show(text, rows + [[button('❌ Cancel', 'cancel')]])


def root():
    bot_call('sendMessage', chat_id=admin_id(),
        text='Video Tales control menu\nChoose a button below. You can still send/forward videos directly. Use Menu or Cancel to leave a form.',
        reply_markup={'keyboard': [[{'text': label} for label in row] for row in ROOT],
                      'resize_keyboard': True, 'is_persistent': True})


def link_list(page=0):
    links = list(HubLink.objects.all()[page * 8:page * 8 + 9])
    rows = [[button(f'{link.pk}. {link.title[:30]} {"✓" if link.is_active else "(hidden)"}', f'link:{link.pk}')] for link in links[:8]]
    if page: rows.append([button('← Previous', f'linklist:{page - 1}')])
    if len(links) > 8: rows.append([button('Next →', f'linklist:{page + 1}')])
    show('Select a link to edit its title, URL, photo, position or visibility.', rows)


def link_card(identifier):
    link = HubLink.objects.get(pk=identifier)
    show(f'{link.pk}. {link.title}\n{link.url}\n{link.description}\nStatus: {"Shown" if link.is_active else "Hidden"}', [
        [button('✏️ Title', f'field:{link.pk}:title'), button('🔗 URL', f'field:{link.pk}:url')],
        [button('📝 Description', f'field:{link.pk}:description'), button('🖼 Photo', f'photo:{link.pk}')],
        [button('↕️ Move', f'field:{link.pk}:position'), button('Hide' if link.is_active else 'Show', f'visible:{link.pk}:{"off" if link.is_active else "on"}')],
        [button('← All links', 'linklist:0')],
    ])


def dispatch(action):
    if action in ('root', 'cancel'):
        clear(); root(); return
    if action == 'videos':
        clear()
        show('Video tools', [
            [{'text': '📤 Upload one / multiple videos', 'web_app': {'url': origin() + '/telegram/upload/'}}],
            [button('📨 Forward videos here', 'forward'), button('✏️ Change video title', 'titles')],
            [button('🎞 Get share preview', 'previews'), button('🧾 Upload status', 'jobs')],
            [{'text': '🌐 Open video website', 'url': 'https://video-tales.pages.dev/videos/'}],
        ])
    elif action == 'forward':
        clear()
        from .telegram_jobs import forward_limit
        show(f'Select and forward videos into this private chat. Limit: {forward_limit() // 1_000_000} MB per forwarded file. Larger files can use Upload videos (500 MB each). Reply to an upload acknowledgement to set its title.', [[button('← Video tools', 'videos')]])
    elif action == 'links':
        clear()
        show('Manage your link-in-bio page', [
            [button('➕ Add link', 'add'), button('✏️ Manage links', 'linklist:0')],
            [{'text': '🌐 Open my link page', 'url': 'https://video-tales.pages.dev/links/'}],
            [button('⚙️ Page title, bio, photo & ads', 'profile')],
        ])
    elif action == 'add':
        clear(); prompt('add_title', 'What title should the new link show? Send the title (up to 120 characters).')
    elif action.startswith('linklist:'):
        clear(); link_list(max(0, int(action.split(':')[1])))
    elif action.startswith('link:'):
        clear(); link_card(int(action.split(':')[1]))
    elif action.startswith('field:'):
        _, identifier, field = action.split(':')
        if field not in ('title', 'url', 'description', 'position'): return
        link = HubLink.objects.get(pk=int(identifier))
        clear(); prompt('edit_link', f'{link.title}\nSend the new {field}.' + (' Use a number: 1 = first.' if field == 'position' else ''),
                        {'id': link.pk, 'field': field}, skip=field == 'description')
    elif action.startswith('photo:'):
        from .telegram_links import handle
        clear(); handle({'text': '/linkphoto ' + action.split(':')[1]}, None)
        show('Send the photo now. The bot will attach it to this link.', [[button('❌ Cancel photo', 'cancel')]])
    elif action.startswith('visible:'):
        _, identifier, desired = action.split(':')
        if desired not in ('on', 'off'): return
        link = HubLink.objects.get(pk=int(identifier))
        link.is_active = desired == 'on'; link.save(update_fields=['is_active', 'updated_at'])
        link_card(link.pk)
    elif action == 'profile':
        clear()
        show('Link page settings', [
            [button('✏️ Page name', 'profilefield:title'), button('📝 Bio', 'profilefield:bio')],
            [button('🖼 Profile photo', 'profilephoto')],
            [button('Ads ON', 'ads:on'), button('Ads OFF', 'ads:off')],
        ])
    elif action.startswith('profilefield:'):
        field = action.split(':')[1]
        if field not in ('title', 'bio'): return
        clear(); prompt('profile_field', 'Send the new page name.' if field == 'title' else 'Send the new page bio.', {'field': field})
    elif action == 'profilephoto':
        from .telegram_links import handle
        clear(); handle({'text': '/hubphoto'}, None)
        show('Send your profile photo now.', [[button('❌ Cancel photo', 'cancel')]])
    elif action.startswith('ads:'):
        from .telegram_links import handle
        clear()
        handle({'text': '/hubads ' + action.split(':')[1]}, None)
    elif action == 'channel':
        clear()
        setting = TelegramDestination.objects.filter(owner_id=admin_id()).first()
        current = setting.title or setting.chat_id if setting and setting.chat_id else 'Not connected'
        show('Auto-share channel: ' + current, [[button('🔌 Connect / change channel', 'connect')],
            [button('🔎 Current channel', 'channelstatus'), button('Disconnect', 'disconnect')]])
    elif action in ('connect', 'channelstatus', 'disconnect'):
        from .telegram_channels import handle
        clear()
        handle({'text': {'connect': '/connect', 'channelstatus': '/channel', 'disconnect': '/disconnect'}[action]})
        if action == 'connect':
            prompt('channel_target', 'Forward one message from your channel, or send its -100... ID / public @username. Add the bot as channel admin with Post Messages permission first.')
    elif action == 'dashboard':
        clear(); show('Statistics dashboard (admin login required).', [[{'text': '📊 Open statistics', 'url': origin() + '/dashboard/'}]])
    elif action == 'reset':
        clear()
        from .recovery import send_reset_link
        send_reset_link()
    elif action in ('titles', 'previews'):
        clear()
        if action == 'titles':
            jobs = TelegramVideoJob.objects.filter(owner_id=admin_id()).order_by('-created_at')[:10]
            rows = [[button(job.title[:42], 'title:' + job.pk.hex)] for job in jobs]
        else:
            rows = [[button(video.title[:42], f'preview:{video.pk}')] for video in Video.objects.filter(is_published=True)[:10]]
        show('Select a recent video.' if rows else 'No videos found yet.', rows)
    elif action.startswith('title:'):
        job = TelegramVideoJob.objects.get(pk=action.split(':')[1], owner_id=admin_id())
        clear()
        prompt('video_title', f'Current title: {job.title}\nSend the new title (up to 200 characters).', {'id': job.pk.hex})
    elif action.startswith('preview:'):
        from .telegram_jobs import enqueue_share
        video = Video.objects.get(pk=int(action.split(':')[1]), is_published=True)
        clear()
        enqueue_share(video, resend=True)
        show('Your video preview and link have been queued.', [[button('← Video tools', 'videos')]])
    elif action == 'jobs':
        clear()
        jobs = TelegramVideoJob.objects.filter(owner_id=admin_id()).order_by('-created_at')[:10]
        show('\n'.join(f'{job.title[:50]} — {job.status}' for job in jobs) or 'No upload jobs yet.', [[button('Refresh', 'jobs')]])
    elif action == 'skip':
        receive_text('', skipped=True)
    elif action.startswith('save_link:'):
        with transaction.atomic():
            state = BotMenuState.objects.select_for_update().filter(owner_id=admin_id(), action='add_review').first()
            if not state or state.data.get('nonce') != action.split(':')[1] or timezone.now() - state.updated_at > timedelta(minutes=30):
                show('This form expired. Choose Add link again.', [[button('➕ Add link', 'add')]]); return
            from django.db.models import Max
            values = {key: state.data[key] for key in ('title', 'url', 'description')}
            link = HubLink.objects.create(**values, position=(HubLink.objects.aggregate(value=Max('position'))['value'] or 0) + 10)
            state.delete()
        link_card(link.pk)


def receive_text(text, skipped=False, update_id=None):
    state = BotMenuState.objects.filter(owner_id=admin_id()).first()
    if not state: return False
    if timezone.now() - state.updated_at > timedelta(minutes=30):
        clear(); show('The form expired. Please start again.', []); return True
    from .telegram_links import checked_url, handle as link_command
    data = state.data
    if update_id is not None and data.get('_last_update_id') == update_id:
        return True
    if skipped and not (state.action == 'add_description' or (state.action == 'edit_link' and data.get('field') == 'description')):
        show('Please answer the current question or tap Cancel.', [[button('❌ Cancel', 'cancel')]]); return True
    try:
        if state.action == 'add_title':
            if not 1 <= len(text) <= 120: raise ValueError('Send a title within 120 characters.')
            prompt('add_url', 'Now send the destination URL (for example https://t.me/yourchannel).', {'title': text, '_last_update_id': update_id})
        elif state.action == 'add_url':
            data['url'] = checked_url(text)
            data['_last_update_id'] = update_id
            prompt('add_description', 'Send a short description, or tap Skip.', data, skip=True)
        elif state.action == 'add_description':
            if len(text) > 240: raise ValueError('Keep the description within 240 characters.')
            data['description'] = text
            data['nonce'] = uuid4().hex[:8]
            data['_last_update_id'] = update_id
            BotMenuState.objects.update_or_create(owner_id=admin_id(), defaults={'action': 'add_review', 'data': data})
            show(f'Ready to publish this link?\n\n{data["title"]}\n{data["url"]}\n{text}', [[button('✅ Save link', 'save_link:' + data['nonce'])], [button('❌ Cancel', 'cancel')]])
        elif state.action == 'edit_link':
            link = HubLink.objects.get(pk=data['id']); field = data['field']
            if field == 'url': text = checked_url(text)
            elif field == 'position':
                link_command({'text': f'/movelink {link.pk} {int(text)}'}, None)
                state.delete(); link_card(link.pk); return True
            elif len(text) > (120 if field == 'title' else 240) or (field == 'title' and not text):
                raise ValueError('Enter a valid title/description within the allowed length.')
            setattr(link, field, text); link.save(); state.delete(); link_card(link.pk)
        elif state.action == 'profile_field':
            field = data['field']; maximum = 80 if field == 'title' else 240
            if not 1 <= len(text) <= maximum: raise ValueError(f'Use 1–{maximum} characters.')
            profile, _ = HubProfile.objects.get_or_create(pk=1)
            setattr(profile, field, text); profile.save(); state.delete()
            show('Page updated. Changes can take about a minute.', [[button('← Page settings', 'profile')]])
        elif state.action == 'channel_target':
            from .telegram_channels import handle
            handle({'text': '/connect ' + text}); state.delete()
        elif state.action == 'video_title':
            if not 1 <= len(text) <= 200: raise ValueError('Use 1–200 characters for the title.')
            job = TelegramVideoJob.objects.get(pk=data['id'], owner_id=admin_id())
            with transaction.atomic():
                job = TelegramVideoJob.objects.select_for_update().get(pk=job.pk)
                job.title = text; job.save(update_fields=['title'])
                video = job.video
            if video:
                from .telegram_titles import handle
                handle({'text': f'/title https://video-tales.pages.dev{video.get_absolute_url()} {text}'})
            else:
                show('Queued video title updated.', [[button('← Video tools', 'videos')]])
            state.delete()
        else:
            show('Use Save link or Cancel to finish this form.', [[button('✅ Save link', 'save_link:' + data['nonce'])], [button('❌ Cancel', 'cancel')]])
    except (ValueError, ValidationError, KeyError, HubLink.DoesNotExist, TelegramVideoJob.DoesNotExist) as error:
        text = 'Send a valid public HTTP/HTTPS link.' if isinstance(error, ValidationError) else str(error) if isinstance(error, ValueError) else 'This item no longer exists. Open the menu and select it again.'
        show(text, [[button('❌ Cancel', 'cancel')]])
    return True


def handle_message(message, update_id=None):
    text = (message.get('text') or '').strip()
    commands = {'/start': 'root', '/start links': 'links', '/menu': 'root', '/cancel': 'cancel', '/links': 'links', '/addlink': 'add',
        '/editlink': 'linklist:0', '/linkphoto': 'linklist:0', '/movelink': 'linklist:0', '/hidelink': 'linklist:0',
        '/showlink': 'linklist:0', '/removelink': 'linklist:0', '/hubtitle': 'profilefield:title', '/hubbio': 'profilefield:bio',
        '/hubphoto': 'profilephoto', '/hubads': 'profile', '/title': 'titles', '/preview': 'previews', '/connect': 'connect',
        '/channel': 'channel', '/disconnect': 'disconnect', '/dashboard': 'dashboard', '/help': 'root'}
    if text in LABELS or text in commands:
        dispatch(LABELS[text] if text in LABELS else commands[text]); return True
    if text.startswith('/'):
        BotMenuState.objects.filter(owner_id=admin_id()).delete(); return False
    state = BotMenuState.objects.filter(owner_id=admin_id()).first()
    if state and state.action == 'channel_target' and message.get('forward_origin', {}).get('type') == 'channel':
        BotMenuState.objects.filter(owner_id=admin_id()).delete()
        return False  # Existing channel connector verifies this forwarded message.
    if text and state: return receive_text(text, update_id=update_id)
    return False


def handle_callback(query):
    message = query.get('message', {})
    if str(query.get('from', {}).get('id')) != admin_id() or message.get('chat', {}).get('type') != 'private' or str(message.get('chat', {}).get('id')) != admin_id():
        return
    bot_call('answerCallbackQuery', callback_query_id=query['id'])
    data = query.get('data', '')
    if not data.startswith('m:'): return
    try:
        dispatch(data[2:])
    except (ValueError, ValidationError, KeyError, HubLink.DoesNotExist, TelegramVideoJob.DoesNotExist, Video.DoesNotExist):
        show('That item is unavailable. Open the menu and select it again.', [])


def configure_menu(call=None):
    invoke = call or bot_call
    commands = [{'command': name, 'description': description} for name, description in [
        ('menu', 'Open all control buttons'), ('start', 'Open the main menu'), ('links', 'Manage link page'),
        ('addlink', 'Add a link step by step'), ('title', 'Change a recent video title'), ('preview', 'Get a video preview'),
        ('connect', 'Connect an auto-share channel'), ('channel', 'View channel connection'),
        ('dashboard', 'Open video statistics'), ('resetpassword', 'Get a private password reset link'), ('cancel', 'Cancel current form')]]
    invoke('setMyCommands', commands=commands, scope={'type': 'chat', 'chat_id': int(admin_id())})
    invoke('setChatMenuButton', chat_id=int(admin_id()), menu_button={'type': 'commands'})
