"""Admin recovery approved through the already configured Telegram owner."""
import os
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.views import PasswordResetConfirmView, PasswordResetCompleteView
from django.shortcuts import render
from django.urls import reverse, reverse_lazy
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET


@never_cache
@require_GET
def reset_help(request):
    response = render(request, 'videos/admin_password_reset_help.html')
    response['X-Robots-Tag'] = 'noindex, nofollow'
    return response


def recovery_user():
    username = os.environ.get('DJANGO_SUPERUSER_USERNAME', '')
    return get_user_model().objects.filter(username=username, is_active=True, is_superuser=True).first()


def send_reset_link():
    from .telegram import admin_id, bot_call, origin
    user = recovery_user()
    host = os.environ.get('ADMIN_SITE_ORIGIN') or origin()
    parsed = urlsplit(host)
    if (not user or parsed.scheme != 'https' or not parsed.hostname or parsed.username
            or parsed.password or parsed.path not in ('', '/') or parsed.query or parsed.fragment):
        raise OSError('Admin recovery is not configured')
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    url = host.rstrip('/') + reverse('admin_password_reset_confirm', kwargs={'uidb64': uid, 'token': token})
    bot_call('sendMessage', chat_id=admin_id(),
             text=f'Set a new Video Tales admin password (valid for 15 minutes):\n{url}\n\nDo not share this link. Ignore it if you did not request recovery.',
             protect_content=True, link_preview_options={'is_disabled': True})


class AdminResetConfirm(PasswordResetConfirmView):
    template_name = 'videos/admin_password_reset_confirm.html'
    success_url = reverse_lazy('admin_password_reset_complete')
    post_reset_login = False

    def get_user(self, uidb64):
        user = super().get_user(uidb64)
        expected = recovery_user()
        return user if user and expected and user.pk == expected.pk else None


class AdminResetComplete(PasswordResetCompleteView):
    template_name = 'videos/admin_password_reset_complete.html'
