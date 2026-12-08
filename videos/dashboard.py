import json
from urllib.request import Request, urlopen

from django.contrib.admin.views.decorators import staff_member_required
from django.http import JsonResponse
from django.shortcuts import render

from .models import Video


@staff_member_required
def dashboard(request):
    response = render(request, 'videos/dashboard.html')
    response['Cache-Control'] = 'no-store'
    response['X-Robots-Tag'] = 'noindex, nofollow'
    return response


@staff_member_required
def dashboard_data(request):
    videos = list(Video.objects.order_by('-created_at').values('slug', 'title', 'is_published', 'created_at'))
    error = ''
    stats = {}
    try:
        source = Request('https://video-tales.pages.dev/api/engagement/stats/', headers={'User-Agent': 'Mozilla/5.0 (compatible; VideoTalesDashboard/1.0)'})
        with urlopen(source, timeout=10) as response:
            stats = json.load(response)
        if not isinstance(stats.get('videos'), dict):
            raise ValueError('Invalid analytics response')
    except (OSError, ValueError):
        error = 'Live analytics are temporarily unavailable. Upload totals are still shown.'
    for video in videos:
        video['watch_url'] = 'https://video-tales.pages.dev/videos/' + video['slug'] + '/'
        video['metrics'] = stats.get('videos', {}).get(video['slug'], {})
    totals = {'uploaded': len(videos), 'published': sum(video['is_published'] for video in videos),
              'drafts': sum(not video['is_published'] for video in videos)}
    for key in ('views', 'opens', 'play_clicks', 'likes', 'dislikes'):
        totals[key] = sum(video['metrics'].get(key, 0) for video in videos) if not error else None
    totals['unique_viewers'] = stats.get('unique_viewers') if not error else None
    result = JsonResponse({'totals': totals, 'videos': videos, 'error': error,
                           'updated_at': stats.get('generated_at')})
    result['Cache-Control'] = 'no-store'
    return result
