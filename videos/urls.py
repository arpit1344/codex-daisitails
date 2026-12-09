from django.urls import path

from . import dashboard, link_hub, public_uploads, telegram, views
from . import forward_bot

urlpatterns = [
    path('telegram/forward/webhook/', forward_bot.webhook, name='forward_bot_webhook'),
    path('links/', link_hub.page, name='link_hub'),
    path('public/links/', link_hub.data, name='link_hub_data'),
    path('api/links/', link_hub.data, name='link_hub_data_local'),
    path('dashboard/', dashboard.dashboard, name='dashboard'),
    path('dashboard/data/', dashboard.dashboard_data, name='dashboard_data'),
    path('', views.home, name='home'),
    path('videos/', views.video_list, name='video_list'),
    path('videos/<slug:slug>/', views.video_detail, name='video_detail'),
    path('videos/<slug:slug>/play/', views.public_playback, name='public_playback'),
    path('telegram/webhook/', telegram.webhook, name='telegram_webhook'),
    path('telegram/upload/', telegram.upload_page, name='telegram_upload'),
    path('telegram/upload/action/', telegram.upload_action, name='telegram_upload_action'),
    path('public/uploads/', public_uploads.cards, name='public_upload_cards'),
    path('public/uploads/<slug:slug>/', public_uploads.detail, name='public_upload_detail'),
]
