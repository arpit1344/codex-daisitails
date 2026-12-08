from django.test import TestCase

from .models import Video


class PublicUploadTests(TestCase):
    def setUp(self):
        self.video = Video.objects.create(title='Phone upload <test>',
            slug='telegram-' + 'a' * 32, file='videos/phone.mp4', is_published=True)
        self.draft = Video.objects.create(title='Private upload',
            slug='telegram-' + 'b' * 32, file='videos/draft.mp4')

    def test_feed_only_lists_published_uploads_and_escapes_titles(self):
        Video.objects.create(title='Static catalog entry', slug='existing', file='videos/old.mp4', is_published=True)
        response = self.client.get('/public/uploads/')
        self.assertContains(response, 'Phone upload &lt;test&gt;')
        self.assertNotContains(response, self.draft.title)
        self.assertNotContains(response, 'Static catalog entry')
        self.assertEqual(response['X-Robots-Tag'], 'noindex')

    def test_watch_page_has_same_domain_playback_ads_and_canonical(self):
        response = self.client.get('/public/uploads/' + self.video.slug + '/')
        self.assertContains(response, 'https://video-tales.pages.dev' + self.video.get_absolute_url())
        self.assertContains(response, self.video.get_absolute_url() + 'play/')
        self.assertContains(response, 'cc40a234ec863e01531c782ca524f47e')
        self.assertContains(response, 'b9afd2f305d49b1ec1c7ce745649bb79')
        self.assertContains(response, 'a490c94c107333f8d1c392b10a3de73e')
        self.assertContains(response, 'ad-main-wide.html')
        self.assertContains(response, 'ad-main-narrow.html')
        self.assertContains(response, 'ad-main-tall.html')
        self.assertContains(response, '7cc4ccd5d79adcc44261f0a478c37cab')
        self.assertEqual(self.client.get('/public/uploads/' + self.draft.slug + '/').status_code, 404)
