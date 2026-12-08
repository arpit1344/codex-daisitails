"""Durable, owner-only Telegram file downloads and automatic publication."""
from datetime import timedelta
from pathlib import Path
import re
import subprocess
import tempfile
import time
import json
import os
from uuid import uuid4
from urllib.request import Request, build_opener, urlopen

import imageio_ffmpeg
from django.core.files import File
from django.db import transaction
from django.utils import timezone

from .importer import NoRedirect
from .models import TelegramVideoJob, Video
from .telegram import EXTENSIONS, admin_id, api_base, bot_call, origin, token

LIMIT = 20_000_000
PUBLIC = 'https://video-tales.pages.dev'


def forward_limit():
    return 500_000_000 if (os.environ.get('TELEGRAM_LOCAL_FILE_ROOT') and api_base() != 'https://api.telegram.org') else LIMIT


def enqueue_share(video, resend=False):
    from .telegram_channels import destination
    job, created = TelegramVideoJob.objects.get_or_create(video=video, defaults={
        'update_id': -video.pk, 'owner_id': admin_id(), 'file_id': '',
        'filename': Path(video.file.name).name, 'file_size': 0, 'title': video.title,
        'duration': video.duration_seconds,
        'destination_chat_id': destination(),
    })
    if resend and not created and job.status in ('done', 'failed'):
        TelegramVideoJob.objects.filter(pk=job.pk).update(
            status='queued', attempts=0, next_attempt=timezone.now(), owner_id=admin_id(), error='',
            owner_delivered=False, channel_delivered=False, destination_chat_id=destination())
    return job


def enqueue(update, message, media):
    from .telegram_channels import destination
    filename = str(media.get('file_name', 'video.mp4'))[:255]
    extension = Path(filename).suffix.lower()
    size = media.get('file_size')
    if extension not in EXTENSIONS:
        bot_call('sendMessage', chat_id=admin_id(), text='Send an MP4, WebM or OGV video. Other document formats are not supported.')
        return
    limit = forward_limit()
    if not isinstance(size, int) or not 8 <= size <= limit:
        bot_call('sendMessage', chat_id=admin_id(),
                 text=f'Telegram direct forwarding on this server supports videos up to {limit // 1_000_000} MB. Use Upload Video for files up to 500 MB.',
                 reply_markup={'inline_keyboard': [[{'text': 'Upload Video', 'web_app': {'url': origin() + '/telegram/upload/'}}]]})
        return
    update_id = update.get('update_id')
    file_id = media.get('file_id')
    if not isinstance(update_id, int) or not isinstance(file_id, str) or not 1 <= len(file_id) <= 512:
        return
    caption = str(message.get('caption') or '').strip()
    duration = media.get('duration', 0)
    duration = min(duration, 86400) if isinstance(duration, int) and duration >= 0 else 0
    fallback = Path(filename).stem.replace('_', ' ').strip()
    if not re.search(r'[^\W\d_]', fallback, re.UNICODE):
        fallback = 'Video ' + timezone.localtime().strftime('%d %b %H:%M')
    job, created = TelegramVideoJob.objects.get_or_create(update_id=update_id, defaults={
        'owner_id': admin_id(), 'file_id': file_id, 'filename': filename, 'file_size': size,
        'title': (caption.splitlines()[0] if caption else fallback)[:200] or 'New video',
        'description': caption[:4000], 'duration': duration,
        'destination_chat_id': destination(),
    })
    if created:
        reply = bot_call('sendMessage', chat_id=admin_id(), text=f'Received: {filename}\nTitle: {job.title}\nUploading and preparing your preview. Reply to this message with a new title to rename this video, or use /title last Your title.')
        if isinstance(reply, dict) and isinstance(reply.get('message_id'), int):
            TelegramVideoJob.objects.filter(pk=job.pk).update(acknowledgement_message_id=reply['message_id'])


def download(job, destination):
    info = bot_call('getFile', file_id=job.file_id)
    remote = info.get('file_path', '')
    root = os.environ.get('TELEGRAM_LOCAL_FILE_ROOT')
    local = None
    if root and forward_limit() > LIMIT:
        root = Path(root).resolve(strict=True)
        local = Path(remote).resolve(strict=True)
        if not local.is_relative_to(root) or not local.is_file():
            raise ValueError('Telegram file is outside the shared storage directory')
    elif (not re.fullmatch(r'[A-Za-z0-9_./-]+', remote) or remote.startswith('/')
            or any(part in ('.', '..') for part in remote.split('/'))):
        raise ValueError('Invalid Telegram file path')
    size = info.get('file_size', job.file_size)
    limit = forward_limit()
    if not isinstance(size, int) or not 8 <= size <= limit:
        raise ValueError('Video exceeds Telegram download limit')
    request = Request(f'{api_base()}/file/bot{token()}/{remote}') if not local else None
    deadline = time.monotonic() + (1800 if local else 180)
    received = 0
    source = local.open('rb') if local else build_opener(NoRedirect).open(request, timeout=20)
    with source as response, destination.open('wb') as output:
        while True:
            chunk = response.read(128 * 1024)
            if not chunk:
                break
            received += len(chunk)
            if received > limit or time.monotonic() > deadline:
                raise ValueError('Download limit exceeded')
            output.write(chunk)
    if received != size:
        raise ValueError('Incomplete Telegram download')
    with destination.open('rb') as source:
        header = source.read(16)
    extension = destination.suffix
    if not {'.mp4': header[4:8] == b'ftyp', '.webm': header.startswith(b'\x1aE\xdf\xa3'),
            '.ogv': header.startswith(b'OggS')}[extension]:
        raise ValueError('Unsupported video data')


def extract_thumbnail(source, target, duration):
    subprocess.run([
        imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-loglevel', 'error',
        '-protocol_whitelist', 'file,pipe', '-ss', '1' if duration > 2 else '0',
        '-i', str(source), '-frames:v', '1', '-an', '-sn', '-dn',
        '-vf', 'scale=1280:720:force_original_aspect_ratio=decrease',
        '-q:v', '3', '-y', str(target),
    ], check=True, timeout=90, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not target.is_file() or target.stat().st_size == 0:
        raise ValueError('Could not generate thumbnail')


def extract_preview(source, target):
    subprocess.run([
        imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-loglevel', 'error',
        '-protocol_whitelist', 'file,pipe', '-i', str(source), '-t', '3',
        '-map', '0:v:0', '-an', '-sn', '-dn', '-threads', '1',
        '-vf', 'fps=15,scale=480:480:force_original_aspect_ratio=decrease:force_divisible_by=2',
        '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-crf', '28',
        '-maxrate', '700k', '-bufsize', '1M', '-movflags', '+faststart', '-y', str(target),
    ], check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not target.is_file() or not 1 <= target.stat().st_size <= 8_000_000:
        raise ValueError('Could not generate preview')


def ensure_preview(video):
    if video.preview:
        return
    with tempfile.TemporaryDirectory(prefix='video-preview-') as directory:
        source = Path(directory) / ('source' + Path(video.file.name).suffix.lower())
        clip = Path(directory) / 'preview.mp4'
        size = 0
        with video.file.open('rb') as remote, source.open('wb') as output:
            while chunk := remote.read(256 * 1024):
                size += len(chunk)
                if size > 500_000_000:
                    raise ValueError('Video exceeds upload limit')
                output.write(chunk)
        extract_preview(source, clip)
        with clip.open('rb') as stream:
            video.preview.save('preview.mp4', File(stream), save=False)
        video.save(update_fields=['preview'])


def send_preview(video, owner):
    ensure_preview(video)
    link = PUBLIC + video.get_absolute_url()
    fields = {'chat_id': owner, 'caption': f'{video.title}\n\nWatch full video:\n{link}',
              'supports_streaming': 'true', 'reply_markup': json.dumps({
                  'inline_keyboard': [[{'text': 'Watch full video', 'url': link}]],
              })}
    boundary = 'VideoTales' + uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    with video.preview.open('rb') as stream:
        clip = stream.read(8_000_001)
    if len(clip) > 8_000_000:
        raise ValueError('Preview is too large')
    parts.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="video"; filename="preview.mp4"\r\nContent-Type: video/mp4\r\n\r\n'.encode(),
                  clip, f'\r\n--{boundary}--\r\n'.encode()])
    request = Request(f'{api_base()}/bot{token()}/sendVideo', data=b''.join(parts),
                      headers={'Content-Type': 'multipart/form-data; boundary=' + boundary})
    with urlopen(request, timeout=90) as response:
        result = json.load(response)
        if not result.get('ok'):
            raise OSError('Telegram rejected video preview')
        return result.get('result', {}).get('message_id')


def create_video(job):
    video = Video(title=job.title, slug='telegram-' + job.pk.hex, description=job.description)
    if job.duration:
        video.duration = (f'{job.duration // 3600}:{job.duration // 60 % 60:02d}:{job.duration % 60:02d}'
                          if job.duration >= 3600 else f'{job.duration // 60}:{job.duration % 60:02d}')
    try:
        with tempfile.TemporaryDirectory(prefix='video-tales-') as directory:
            source = Path(directory) / ('video' + Path(job.filename).suffix.lower())
            cover = Path(directory) / 'thumbnail.jpg'
            clip = Path(directory) / 'preview.mp4'
            download(job, source)
            extract_thumbnail(source, cover, job.duration)
            extract_preview(source, clip)
            with clip.open('rb') as stream:
                video.preview.save('preview.mp4', File(stream), save=False)
            with source.open('rb') as stream:
                video.file.save(source.name, File(stream), save=False)
            with cover.open('rb') as stream:
                video.thumbnail = File(stream, name=cover.name)
                with transaction.atomic():
                    current = TelegramVideoJob.objects.select_for_update().get(pk=job.pk)
                    video.title = current.title
                    video.is_published = True
                    video.save()
                    job.video = video
                    job.save(update_fields=['video'])
    except Exception:
        if video.file and video.file._committed:
            video.file.delete(save=False)
        if video.thumbnail and video.thumbnail._committed:
            video.thumbnail.delete(save=False)
        if video.preview and video.preview._committed:
            video.preview.delete(save=False)
        raise
    return video


def process_next():
    now = timezone.now()
    lease_minutes = 60 if forward_limit() > LIMIT else 20
    TelegramVideoJob.objects.filter(status='processing', started_at__lt=now - timedelta(minutes=lease_minutes)).update(
        status='queued', next_attempt=now)
    job = TelegramVideoJob.objects.filter(status='queued', next_attempt__lte=now).order_by('created_at').first()
    if not job or not TelegramVideoJob.objects.filter(pk=job.pk, status='queued').update(
            status='processing', started_at=now, attempts=job.attempts + 1):
        return False
    job.attempts += 1
    if job.owner_id != admin_id():
        TelegramVideoJob.objects.filter(pk=job.pk).update(status='failed', error='Owner configuration changed.')
        return True
    try:
        video = job.video or create_video(job)
        if not job.owner_delivered:
            message_id = send_preview(video, job.owner_id)
            TelegramVideoJob.objects.filter(pk=job.pk).update(owner_delivered=True, owner_message_id=message_id if isinstance(message_id, int) else None)
        from .telegram_channels import destination
        if job.destination_chat_id and not job.channel_delivered and destination() == job.destination_chat_id:
            video.refresh_from_db(fields=['title'])
            message_id = send_preview(video, job.destination_chat_id)
            TelegramVideoJob.objects.filter(pk=job.pk).update(channel_delivered=True, channel_message_id=message_id if isinstance(message_id, int) else None)
        TelegramVideoJob.objects.filter(pk=job.pk).update(status='done', error='')
    except Exception:
        failed = job.attempts >= 3
        TelegramVideoJob.objects.filter(pk=job.pk).update(
            status='failed' if failed else 'queued', next_attempt=now + timedelta(seconds=30 * job.attempts),
            error='Video processing or delivery failed. Retry by sending the video again.')
        if failed:
            try:
                text = ('Preview could not be sent. Full video: ' + PUBLIC + job.video.get_absolute_url()
                        + '\nRetry with /preview ' + PUBLIC + job.video.get_absolute_url()) if job.video else (
                            'I could not finish processing this video. Please send it again. Use MP4 (H.264) up to 20 MB.')
                bot_call('sendMessage', chat_id=job.owner_id,
                         text=text)
            except OSError:
                pass
    return True
