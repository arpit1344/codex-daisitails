"""Owner-only title edits for queued uploads and published videos."""
from urllib.parse import urlsplit

from django.db import transaction
from django.db.models import Q

from .models import TelegramVideoJob, Video
from .telegram import admin_id, bot_call


def handle(message):
    text = (message.get('text') or '').strip()
    job = None
    video = None
    if text.startswith('/title'):
        parts = text.split(maxsplit=2)
        if len(parts) != 3:
            bot_call('sendMessage', chat_id=admin_id(), text='Use /title last Your new title, or /title VIDEO_LINK Your new title. You can also reply to an upload acknowledgement with its title.')
            return True
        selector, title = parts[1:]
        if selector == 'last':
            job = TelegramVideoJob.objects.filter(owner_id=admin_id()).order_by('-created_at').first()
        else:
            try:
                parsed = urlsplit(selector)
                segments = parsed.path.strip('/').split('/')
                if parsed.netloc == 'video-tales.pages.dev' and parsed.scheme == 'https' and len(segments) == 2 and segments[0] == 'videos':
                    video = Video.objects.filter(slug=segments[1]).first()
                    job = TelegramVideoJob.objects.filter(video=video, owner_id=admin_id()).first() if video else None
            except ValueError:
                pass
    elif text and not text.startswith('/'):
        reply_id = message.get('reply_to_message', {}).get('message_id')
        if not isinstance(reply_id, int):
            return False
        job = TelegramVideoJob.objects.filter(owner_id=admin_id()).filter(
            Q(acknowledgement_message_id=reply_id) | Q(owner_message_id=reply_id)).first()
        if not job:
            return False
        title = text
    else:
        return False
    title = ' '.join(title.split())
    if not 1 <= len(title) <= 200:
        bot_call('sendMessage', chat_id=admin_id(), text='Enter a title between 1 and 200 characters.')
        return True
    if not job and not video:
        bot_call('sendMessage', chat_id=admin_id(), text='Video not found. Reply to its upload acknowledgement or use /title with its website link.')
        return True
    with transaction.atomic():
        if job:
            job = TelegramVideoJob.objects.select_for_update().get(pk=job.pk)
            job.title = title
            job.save(update_fields=['title'])
            video = job.video
        if video:
            Video.objects.filter(pk=video.pk).update(title=title)
            video.title = title
    failed = False
    if video and job:
        from .telegram_channels import destination
        for chat, message_id in ((job.owner_id, job.owner_message_id),
                (job.destination_chat_id if destination() == job.destination_chat_id else '', job.channel_message_id)):
            if chat and message_id:
                try:
                    bot_call('editMessageCaption', chat_id=chat, message_id=message_id,
                        caption=f'{title}\n\nWatch full video:\nhttps://video-tales.pages.dev{video.get_absolute_url()}',
                        reply_markup={'inline_keyboard': [[{'text': 'Watch full video',
                            'url': 'https://video-tales.pages.dev' + video.get_absolute_url()}]]})
                except OSError:
                    failed = True
    result = f'Title updated: {title}. Website updates can take about a minute.'
    if failed or (job and job.owner_delivered and not job.owner_message_id):
        result += ' To get a fresh share preview, send /preview followed by the video link.'
    bot_call('sendMessage', chat_id=admin_id(), text=result)
    return True
