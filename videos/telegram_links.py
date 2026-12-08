"""Manage public link cards through the configured owner's private bot chat."""
import io
import ipaddress
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener
from uuid import uuid4

from PIL import Image, ImageOps
from botocore.exceptions import BotoCoreError, ClientError
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.validators import URLValidator
from django.db import transaction
from django.db.models import Max

from .importer import NoRedirect
from .models import HubLink, HubProfile
from .telegram import admin_id, api_base, bot_call, token

PUBLIC = 'https://video-tales.pages.dev/links/'
HELP = f'''Your link page: {PUBLIC}

/addlink Title | https://example.com | Optional description
/editlink ID Title | https://example.com | Optional description
/linkphoto ID — then send a photo
/movelink ID POSITION — move to position 1, 2, ...
/hidelink ID or /removelink ID
/showlink ID — restore a hidden link
/hubtitle Your page name
/hubbio Your page description
/hubphoto — then send a profile photo
/hubads on or /hubads off
/cancel — cancel a pending photo

You can send a photo with /addlink ... as its caption to add a link and picture together. Changes appear in about a minute.'''


def checked_url(value):
    value = value.strip()
    if '://' not in value:
        value = 'https://' + value
    URLValidator(schemes=['http', 'https'])(value)
    parsed = urlsplit(value)
    if len(value) > 2000 or parsed.username or parsed.password:
        raise ValueError('Use a public HTTP/HTTPS link without embedded login credentials.')
    host = (parsed.hostname or '').lower()
    if host in ('localhost',) or host.endswith(('.localhost', '.local')):
        raise ValueError('Use a public website link.')
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not address.is_global:
            raise ValueError('Use a public website link.')
    return value


def fields(text):
    pieces = [part.strip() for part in text.split('|', 2)]
    if len(pieces) < 2 or not 1 <= len(pieces[0]) <= 120:
        raise ValueError('Use Title | https://link | Optional description. Title: 1–120 characters.')
    description = pieces[2] if len(pieces) == 3 else ''
    if len(description) > 240:
        raise ValueError('Keep the description within 240 characters.')
    return pieces[0], checked_url(pieces[1]), description


def photo_file(photo):
    file_id = photo.get('file_id')
    if not isinstance(file_id, str) or not 1 <= len(file_id) <= 512:
        raise ValueError('Send an image as a Telegram photo.')
    result = bot_call('getFile', file_id=file_id)
    path = result.get('file_path', '')
    root = os.environ.get('TELEGRAM_LOCAL_FILE_ROOT')
    if root and api_base() != 'https://api.telegram.org':
        candidate = Path(path).resolve(strict=True)
        if not candidate.is_relative_to(Path(root).resolve(strict=True)) or not candidate.is_file():
            raise ValueError('Invalid photo location.')
        stream = candidate.open('rb')
    else:
        if not path or path.startswith('/') or any(part in ('.', '..') for part in path.split('/')) or any(char not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_./-' for char in path):
            raise ValueError('Invalid Telegram photo path.')
        stream = build_opener(NoRedirect).open(Request(f'{api_base()}/file/bot{token()}/{path}'), timeout=20)
    with stream:
        contents = stream.read(5 * 1024 * 1024 + 1)
    if len(contents) > 5 * 1024 * 1024:
        raise ValueError('Choose a photo up to 5 MiB.')
    with Image.open(io.BytesIO(contents)) as original:
        if original.width * original.height > 20_000_000:
            raise ValueError('Choose a smaller photo.')
        image = ImageOps.exif_transpose(original)
        image.thumbnail((1200, 900), Image.Resampling.LANCZOS)
        image = image.convert('RGBA' if image.mode == 'RGBA' else 'RGB')
        output = io.BytesIO()
        image.save(output, 'WEBP', quality=80)
    return ContentFile(output.getvalue(), name=uuid4().hex + '.webp')


def save_photo(target, photo):
    data = photo_file(photo)
    old_name = target.image.name
    target.image.save(data.name, data, save=False)
    with transaction.atomic():
        target.save()
        if old_name and old_name != target.image.name:
            storage = target.image.storage
            def remove_old():
                try:
                    storage.delete(old_name)
                except (OSError, ClientError, BotoCoreError):
                    pass
            transaction.on_commit(remove_old)


def handle(message, update_id):
    raw = (message.get('text') or message.get('caption') or '').strip()
    command, _, arg = raw.partition(' ')
    command = command.split('@')[0]
    if command == '/start' and arg == 'links':
        command = '/links'
    known = {'/links', '/linkshelp', '/addlink', '/editlink', '/linkphoto', '/movelink', '/hidelink',
             '/removelink', '/showlink', '/hubtitle', '/hubbio', '/hubphoto', '/hubads', '/cancel'}
    photos = message.get('photo') or []
    if command not in known and not photos:
        return False
    profile, _ = HubProfile.objects.get_or_create(pk=1)
    if command == '/cancel' and not (profile.pending_photo_link_id or profile.pending_profile_photo):
        return False
    try:
        photo = photos[-1] if photos else None
        if command in ('/links', '/linkshelp'):
            lines = [HELP]
            for link in HubLink.objects.all()[:100]:
                lines.append(f'{link.pk}. {link.title} [{"shown" if link.is_active else "hidden"}]\n{link.url[:100]}')
            chunk = ''
            for line in lines:
                if len(chunk) + len(line) > 3500:
                    bot_call('sendMessage', chat_id=admin_id(), text=chunk, link_preview_options={'is_disabled': True})
                    chunk = ''
                chunk += line + '\n\n'
            bot_call('sendMessage', chat_id=admin_id(), text=chunk, link_preview_options={'is_disabled': True})
            return True
        if command == '/addlink':
            title, url, description = fields(arg)
            defaults = {'title': title, 'url': url, 'description': description,
                        'position': (HubLink.objects.aggregate(value=Max('position'))['value'] or 0) + 10}
            if isinstance(update_id, int):
                link, created = HubLink.objects.get_or_create(source_update_id=update_id, defaults=defaults)
            else:
                link = HubLink.objects.create(**defaults)
            if photo:
                save_photo(link, photo)
            reply = f'Link {link.pk} added: {link.title}\n{PUBLIC}\nUse /linkphoto {link.pk} to add or replace its picture.'
        elif command == '/editlink':
            identifier, _, content = arg.partition(' ')
            link = HubLink.objects.get(pk=int(identifier))
            link.title, link.url, link.description = fields(content)
            link.save()
            if photo:
                save_photo(link, photo)
            reply = f'Link {link.pk} updated. {PUBLIC}'
        elif command in ('/hidelink', '/removelink', '/showlink', '/linkphoto'):
            link = HubLink.objects.get(pk=int(arg))
            if command == '/linkphoto':
                if photo:
                    save_photo(link, photo)
                    profile.pending_photo_link = None
                    profile.pending_profile_photo = False
                    profile.save()
                    reply = f'Picture updated for link {link.pk}. {PUBLIC}'
                else:
                    profile.pending_photo_link = link
                    profile.pending_profile_photo = False
                    profile.save()
                    reply = f'Send the picture for link {link.pk}: {link.title}. Use /cancel to stop.'
            else:
                link.is_active = command == '/showlink'
                link.save(update_fields=['is_active', 'updated_at'])
                reply = f'Link {link.pk} {"shown" if link.is_active else "hidden"}. Use /showlink {link.pk} to restore it.'
        elif command == '/movelink':
            identifier, position = map(int, arg.split())
            with transaction.atomic():
                links = list(HubLink.objects.select_for_update().all())
                selected = next((link for link in links if link.pk == identifier), None)
                if not selected or not 1 <= position <= len(links):
                    raise ValueError('Use /movelink ID POSITION, with an existing link and valid position.')
                links.remove(selected)
                links.insert(position - 1, selected)
                for index, link in enumerate(links):
                    link.position = (index + 1) * 10
                HubLink.objects.bulk_update(links, ['position'])
            reply = f'Link {identifier} moved to position {position}.'
        elif command in ('/hubtitle', '/hubbio'):
            maximum = 80 if command == '/hubtitle' else 240
            if not 1 <= len(arg.strip()) <= maximum:
                raise ValueError(f'Enter text within {maximum} characters after the command.')
            setattr(profile, 'title' if command == '/hubtitle' else 'bio', arg.strip())
            profile.save()
            reply = f'Page updated. {PUBLIC}'
        elif command == '/hubads':
            if arg not in ('on', 'off'):
                raise ValueError('Use /hubads on or /hubads off.')
            profile.ads_enabled = arg == 'on'
            profile.save()
            reply = f'Link page banner ads {arg}.'
        elif command == '/hubphoto':
            if photo:
                save_photo(profile, photo)
                profile.pending_photo_link = None
                profile.pending_profile_photo = False
                profile.save()
                reply = f'Profile picture updated. {PUBLIC}'
            else:
                profile.pending_photo_link = None
                profile.pending_profile_photo = True
                profile.save()
                reply = 'Send the profile picture for your link page, or /cancel.'
        elif command == '/cancel':
            profile.pending_photo_link = None
            profile.pending_profile_photo = False
            profile.save()
            reply = 'Photo update cancelled.'
        elif photo and (profile.pending_photo_link_id or profile.pending_profile_photo):
            target = profile if profile.pending_profile_photo else profile.pending_photo_link
            save_photo(target, photo)
            profile.pending_photo_link = None
            profile.pending_profile_photo = False
            profile.save()
            reply = f'Picture updated. {PUBLIC}'
        elif photo:
            reply = 'To attach this photo, send /linkphoto ID first, or resend it with /addlink Title | URL in the caption.'
        else:
            return False
        bot_call('sendMessage', chat_id=admin_id(), text=reply, link_preview_options={'is_disabled': True})
    except (ValueError, ValidationError, HubLink.DoesNotExist):
        bot_call('sendMessage', chat_id=admin_id(), text='Check the link ID and command format. Use /links for examples. Links must be public HTTP/HTTPS URLs; photos must be valid images up to 5 MiB.')
    except (OSError, ClientError, BotoCoreError, Image.DecompressionBombError):
        bot_call('sendMessage', chat_id=admin_id(), text='Could not finish that photo or storage request. Please retry. If the link was already added, use /linkphoto ID to retry its picture.')
    return True
