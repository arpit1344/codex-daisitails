import hashlib
import hmac
import json
import os
from pathlib import Path
import time
from urllib.parse import parse_qsl, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from PIL import Image
from botocore.exceptions import BotoCoreError, ClientError
from django.core import signing
from django.core.files.storage import storages
from django.http import JsonResponse
from django.shortcuts import render
from django.utils.crypto import salted_hmac
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import Video


EXTENSIONS = {'.mp4': 'video/mp4', '.webm': 'video/webm', '.ogv': 'video/ogg'}
MAX_BYTES = 500_000_000
SALT = 'telegram-video-upload'


def admin_id():
    return os.environ.get('TELEGRAM_ADMIN_ID', '')


def token():
    return os.environ.get('TELEGRAM_BOT_TOKEN', '')


def api_base():
    value = os.environ.get('TELEGRAM_API_BASE_URL', 'https://api.telegram.org').rstrip('/')
    parsed = urlsplit(value)
    if (not parsed.hostname or parsed.username or parsed.password or parsed.path
            or parsed.query or parsed.fragment or (parsed.scheme != 'https' and not (
                parsed.scheme == 'http' and parsed.hostname in ('telegram-api', 'localhost', '127.0.0.1')))):
        raise ValueError('Invalid Telegram API origin')
    return value


def origin():
    return os.environ.get('TELEGRAM_SITE_ORIGIN', '').rstrip('/')


def webhook_secret():
    return os.environ.get('TELEGRAM_WEBHOOK_SECRET') or salted_hmac(
        'telegram-webhook', token(), algorithm='sha256',
    ).hexdigest()


def verified_admin(raw):
    if not token() or not admin_id() or len(raw) > 8192:
        return False
    try:
        fields = dict(parse_qsl(raw, strict_parsing=True))
        signature = fields.pop('hash')
        age = time.time() - int(fields['auth_date'])
        if not -30 <= age <= 7200:
            return False
        check = '\n'.join(f'{key}={value}' for key, value in sorted(fields.items()))
        key = hmac.digest(b'WebAppData', token().encode(), 'sha256')
        expected = hmac.new(key, check.encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, expected) and str(json.loads(fields['user'])['id']) == admin_id()
    except (ValueError, KeyError, TypeError):
        return False


def bot_call(method, _base=None, **data):
    request = Request(
        f'{_base or api_base()}/bot{token()}/{method}',
        data=json.dumps(data).encode(),
        headers={'Content-Type': 'application/json'},
    )
    timeout = 600 if method == 'getFile' and api_base() != 'https://api.telegram.org' else 10
    with urlopen(request, timeout=timeout) as response:
        result = json.load(response)
        if not result.get('ok'):
            raise OSError('Telegram rejected the request')
        return result.get('result')


@csrf_exempt
@require_POST
def webhook(request):
    secret = webhook_secret() if token() else ''
    supplied = request.headers.get('X-Telegram-Bot-Api-Secret-Token', '')
    if not secret or not hmac.compare_digest(secret.encode(), supplied.encode()):
        return JsonResponse({}, status=403)
    try:
        update = json.loads(request.body)
        message = update.get('message', {})
    except (ValueError, AttributeError):
        return JsonResponse({}, status=400)
    if (
        token() and origin() and message.get('chat', {}).get('type') == 'private'
        and str(message.get('from', {}).get('id')) == admin_id()
    ):
        try:
            command = (message.get('text') or '').strip()
            if command in ('/resetpassword', '/start reset_password'):
                from .recovery import send_reset_link
                send_reset_link()
                return JsonResponse({'ok': True})
            from .telegram_channels import handle
            if handle(message):
                return JsonResponse({'ok': True})
            from .telegram_links import handle as handle_links
            if handle_links(message, update.get('update_id')):
                return JsonResponse({'ok': True})
            from .telegram_titles import handle as handle_title
            if handle_title(message):
                return JsonResponse({'ok': True})
            text = message.get('text', '')
            if text.startswith('/preview '):
                try:
                    parsed = urlsplit(text.split(maxsplit=1)[1].strip())
                except ValueError:
                    parsed = urlsplit('')
                slug = parsed.path.strip('/').split('/')
                video = Video.objects.filter(slug=slug[1], is_published=True).first() if (
                    parsed.scheme == 'https' and parsed.netloc == 'video-tales.pages.dev'
                    and len(slug) == 2 and slug[0] == 'videos') else None
                if video:
                    from .telegram_jobs import enqueue_share
                    enqueue_share(video, resend=True)
                    bot_call('sendMessage', chat_id=admin_id(), text='Preparing a shareable video preview and link.')
                else:
                    bot_call('sendMessage', chat_id=admin_id(), text='Use /preview followed by a published Video Tales watch link.')
                return JsonResponse({'ok': True})
            media = message.get('video') or message.get('document')
            if media:
                from .telegram_jobs import enqueue
                enqueue(update, message, media)
                return JsonResponse({'ok': True})
            from .telegram_jobs import forward_limit
            bot_call('sendMessage', chat_id=admin_id(),
                     text=f'Send or forward multiple videos here (up to {forward_limit() // 1_000_000} MB each). They will be queued individually. Add a caption for the title, reply to each upload acknowledgement with a title, or use /title last Your title. Use /connect to connect a channel, /channel to check it, or /disconnect to stop channel posting. The upload page also supports multiple videos.',
                     reply_markup={'inline_keyboard': [[{
                         'text': 'Upload Video', 'web_app': {'url': origin() + '/telegram/upload/'},
                     }]]})
        except OSError:
            return JsonResponse({}, status=502)
    return JsonResponse({'ok': True})


@require_GET
def upload_page(request):
    return render(request, 'videos/telegram_upload.html', {'upload_max_bytes': MAX_BYTES})


@require_POST
def upload_action(request):
    if not verified_admin(request.POST.get('init_data', '')):
        return JsonResponse({'error': 'Open the upload page from your authorized Telegram account.'}, status=403)

    action = request.POST.get('action')
    storage = storages['default']
    if not hasattr(storage, 'bucket'):
        return JsonResponse({'error': 'Object storage is unavailable.'}, status=503)

    client = storage.bucket.meta.client
    bucket = storage.bucket_name
    prefix = storage.location.strip('/')
    try:
        if action == 'start':
            extension = Path(request.POST.get('filename', '')).suffix.lower()
            size = int(request.POST.get('size', '0'))
            title = request.POST.get('title', '').strip()
            if extension not in EXTENSIONS or not 8 <= size <= MAX_BYTES or not 1 <= len(title) <= 200:
                return JsonResponse({'error': 'Choose an MP4, WebM or OGV up to 500 MB and enter a title.'}, status=400)
            upload = {'id': uuid4().hex, 'extension': extension, 'size': size, 'title': title, 'owner': admin_id()}
            key = f'{prefix}/telegram-staging/{upload["id"]}{extension}'
            url = client.generate_presigned_url('put_object', Params={
                'Bucket': bucket, 'Key': key, 'ContentType': EXTENSIONS[extension], 'ContentLength': size,
            }, ExpiresIn=3600)
            return JsonResponse({'url': url, 'type': EXTENSIONS[extension], 'ticket': signing.dumps(upload, salt=SALT)})

        upload = signing.loads(request.POST.get('ticket', ''), salt=SALT, max_age=7200)
        if upload['owner'] != admin_id():
            return JsonResponse({}, status=403)

        extension = upload['extension']
        slug = f'telegram-{upload["id"]}'
        video = Video.objects.filter(slug=slug).first()
        if action == 'finish':
            if video is None:
                video = create_draft(request, upload, slug, storage, extension)
            return JsonResponse({'draft': True})

        if action == 'publish' and video and origin():
            if not video.thumbnail:
                return JsonResponse({'error': 'Add a thumbnail in Django admin first.'}, status=400)
            if not video.is_published:
                Video.objects.filter(pk=video.pk).update(is_published=True)
            link = 'https://video-tales.pages.dev' + video.get_absolute_url()
            from .telegram_jobs import enqueue_share
            enqueue_share(video)
            return JsonResponse({'link': link})
    except (ValueError, signing.BadSignature):
        return JsonResponse({'error': 'Invalid or expired upload, or unsupported media.'}, status=400)
    except (ClientError, BotoCoreError, OSError):
        return JsonResponse({'error': 'Storage or Telegram is temporarily unavailable. Retry this step.'}, status=502)
    return JsonResponse({'error': 'Invalid upload step.'}, status=400)


def create_draft(request, upload, slug, storage, extension):
    thumbnail = request.FILES.get('thumbnail')
    if not thumbnail or not 1 <= thumbnail.size <= 5 * 1024 * 1024:
        raise ValueError('Thumbnail is required')
    try:
        with Image.open(thumbnail) as image:
            if image.width * image.height > 20_000_000:
                raise ValueError('Thumbnail is too large')
            image.verify()
        thumbnail.seek(0)
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError('Invalid thumbnail') from error

    client = storage.bucket.meta.client
    bucket = storage.bucket_name
    prefix = storage.location.strip('/')
    staging = f'{prefix}/telegram-staging/{upload["id"]}{extension}'
    info = client.head_object(Bucket=bucket, Key=staging)
    if info['ContentLength'] != upload['size']:
        raise ValueError('Video size mismatch')
    response = client.get_object(Bucket=bucket, Key=staging, Range='bytes=0-15', IfMatch=info['ETag'])
    with response['Body'] as body:
        header = body.read()
    valid = {
        '.mp4': header[4:8] == b'ftyp',
        '.webm': header.startswith(b'\x1aE\xdf\xa3'),
        '.ogv': header.startswith(b'OggS'),
    }
    if not valid[extension]:
        raise ValueError('Invalid video header')

    name = f'videos/telegram/{uuid4().hex}{extension}'
    client.copy_object(Bucket=bucket, Key=f'{prefix}/{name}',
                       CopySource={'Bucket': bucket, 'Key': staging}, CopySourceIfMatch=info['ETag'])
    video, created = Video.objects.get_or_create(
        slug=slug, defaults={'title': upload['title'], 'file': name, 'thumbnail': thumbnail},
    )
    try:
        if not created:
            client.delete_object(Bucket=bucket, Key=f'{prefix}/{name}')
        client.delete_object(Bucket=bucket, Key=staging)
    except (ClientError, BotoCoreError):
        pass
    return video
