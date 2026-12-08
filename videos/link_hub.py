from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from .models import HubLink, HubProfile


@require_GET
def page(request):
    return render(request, 'videos/link_hub.html')


@require_GET
def data(request):
    profile = HubProfile.objects.first()
    links = HubLink.objects.filter(is_active=True)
    result = JsonResponse({
        'title': profile.title if profile else 'Video Tales',
        'bio': profile.bio if profile else 'All my links, in one place.',
        'image': profile.image.url if profile and profile.image else '',
        'ads_enabled': profile.ads_enabled if profile else True,
        'links': [{'id': link.pk, 'title': link.title, 'url': link.url,
                   'description': link.description, 'image': link.image.url if link.image else ''}
                  for link in links],
    })
    result['Cache-Control'] = 'public, max-age=30'
    return result
