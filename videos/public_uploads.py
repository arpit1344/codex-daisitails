"""Published Telegram uploads rendered for the existing Cloudflare catalog."""
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.views.decorators.http import require_GET

from .edge_seo import structured_video, video_metadata
from .models import Video

PUBLIC = 'https://video-tales.pages.dev'
BACKEND = 'https://video-tales.onrender.com'


def decorate(video):
    video.edge_thumbnail = video.thumbnail.url if video.thumbnail else ''
    video.edge_preview = ''
    video.edge_tags = ' '.join(tag.name for tag in video.tags.all())
    # Edge views are tracked separately, starting at zero for these new uploads.
    video.views = 0
    return video


def published():
    return Video.objects.filter(is_published=True, slug__startswith='telegram-').select_related('category').prefetch_related('tags')


@require_GET
def cards(request):
    html = ''.join(render_to_string('videos/card.html', {
        'video': decorate(video), 'edge_site': True, 'edge_catalog': True,
    }) for video in published())
    response = HttpResponse(html)
    response['Cache-Control'] = 'public, max-age=30'
    response['X-Robots-Tag'] = 'noindex'
    return response


@require_GET
def detail(request, slug):
    video = decorate(get_object_or_404(published(), slug=slug))
    watch = video.get_absolute_url()
    metadata = video_metadata(video, PUBLIC + watch, PUBLIC + watch + 'play/', video.edge_thumbnail)
    response = render(request, 'videos/edge_detail.html', {
        'edge_site': True, 'main_domain_ads': True, 'engagement': True,
        'video': video, 'canonical_url': PUBLIC + watch, 'social_image': video.edge_thumbnail,
        'meta_description': video.meta_description, 'structured_data': structured_video(metadata),
        'admin_url': BACKEND + '/admin/', 'playback_url': watch + 'play/',
        'watch_url': PUBLIC + watch, 'related': [],
    })
    response['Cache-Control'] = 'public, max-age=30'
    response['X-Robots-Tag'] = 'noindex'
    return response
