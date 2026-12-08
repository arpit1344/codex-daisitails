import io
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from .models import Video


class DashboardTests(TestCase):
    def test_stats_and_page_require_staff_login(self):
        for path in ('/dashboard/', '/dashboard/data/'):
            self.assertEqual(self.client.get(path).status_code, 302)
        user = get_user_model().objects.create_user(username='viewer', password='test')
        self.client.force_login(user)
        self.assertEqual(self.client.get('/dashboard/data/').status_code, 302)

    def staff(self):
        user = get_user_model().objects.create_user(username='owner', password='test', is_staff=True)
        self.client.force_login(user)

    @patch('videos.dashboard.urlopen')
    def test_combines_uploads_and_metrics_without_summing_unique_viewers(self, wire):
        self.staff()
        Video.objects.create(title='One', slug='one', file='one.mp4', is_published=True)
        Video.objects.create(title='Two', slug='two', file='two.mp4', is_published=True)
        Video.objects.create(title='Draft', slug='draft', file='draft.mp4')
        wire.return_value = io.BytesIO(json.dumps({'videos': {
            'one': {'views': 8, 'unique_viewers': 2, 'opens': 10, 'play_clicks': 5},
            'two': {'views': 3, 'unique_viewers': 2, 'opens': 4, 'play_clicks': 2}},
            'unique_viewers': 3, 'generated_at': '2026-12-08T00:00:00Z'}).encode())
        response = self.client.get('/dashboard/data/')
        totals = response.json()['totals']
        self.assertEqual(totals['uploaded'], 3)
        self.assertEqual(totals['drafts'], 1)
        self.assertEqual(totals['views'], 11)
        self.assertEqual(totals['unique_viewers'], 3)
        self.assertEqual(totals['play_clicks'], 7)
        self.assertEqual(response['Cache-Control'], 'no-store')

    @patch('videos.dashboard.urlopen', side_effect=OSError('Unavailable'))
    def test_analytics_failure_does_not_report_fake_zero_views(self, wire):
        self.staff()
        result = self.client.get('/dashboard/data/').json()
        self.assertTrue(result['error'])
        self.assertIsNone(result['totals']['views'])
