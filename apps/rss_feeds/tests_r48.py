import zlib
from types import SimpleNamespace

from django.test import SimpleTestCase

from apps.rss_feeds.text_importer import TextImporter, is_embedded_shell_text


TELEGRAM_SHELL = (
    '<html><body><p>Download for Mac\nContext\nEmbed\nView In Channel\n'
    '&lt;script async src="https://telegram.org/js/telegram-widget.js?24" '
    'data-telegram-post="linux_do_channel/550804" data-width="100%"&gt;&lt;/script&gt;\nCopy</p></body></html>'
)
REAL_RSS = '<p>' + ('这是一篇正常的文章，讨论阅读体验和程序设计。' * 20) + '</p>'


class R48EmbedShellTests(SimpleTestCase):
    def test_telegram_widget_shell_is_not_article_text(self):
        self.assertTrue(is_embedded_shell_text(TELEGRAM_SHELL))

    def test_real_short_article_with_embedded_video_is_kept(self):
        body = '<p>' + ('A real article paragraph with enough prose. ' * 12) + '</p><iframe src="https://example.com/video"></iframe>'
        self.assertFalse(is_embedded_shell_text(body))

    def test_article_quoting_copy_and_iframe_is_not_a_shell(self):
        body = '<p>' + ('这是一段正文，说明如何点击 Copy 以及如何嵌入视频。' * 30) + '</p><iframe src="https://example.com/v"></iframe>'
        self.assertFalse(is_embedded_shell_text(body))

    def test_process_content_refuses_shell_even_when_it_scores_higher(self):
        saved = []
        story = SimpleNamespace(
            story_content_z=zlib.compress(REAL_RSS.encode('utf-8')),
            story_permalink='https://example.com/article',
            image_urls=[],
            original_text_meta={},
            save=lambda: saved.append(story.original_text_meta),
        )
        importer = TextImporter(story=story, story_url='https://example.com/article')
        importer.process_content(TELEGRAM_SHELL, '', 'https://example.com/article', None)
        self.assertEqual(story.original_text_meta.get('status'), 'failed')
        self.assertEqual(story.original_text_meta.get('reason'), 'embedded_shell')
        self.assertFalse(hasattr(story, 'original_text_z'))
