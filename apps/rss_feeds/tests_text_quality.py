from django.test import SimpleTestCase

from apps.rss_feeds.text_importer import TextImporter


class ThinContentTests(SimpleTestCase):
    """The readability fallback only helps if a stub actually counts as thin."""

    def importer(self):
        return TextImporter(story_url="https://example.com/article")

    def test_short_english_extraction_is_thin(self):
        self.assertTrue(self.importer().is_thin_content("<p>Subscribe to read the rest.</p>"))

    def test_full_english_article_is_not_thin(self):
        body = "<p>%s</p>" % ("word " * 200)
        self.assertFalse(self.importer().is_thin_content(body))

    def test_short_chinese_extraction_clears_the_lower_floor(self):
        # 200 Chinese characters carry roughly what 400 English characters do, so
        # the CJK floor has to accept them.
        body = "<p>%s</p>" % ("测试内容" * 50)
        self.assertFalse(self.importer().is_thin_content(body))

    def test_tiny_chinese_extraction_is_still_thin(self):
        self.assertTrue(self.importer().is_thin_content("<p>请订阅后阅读全文。</p>"))

    def test_document_payload_is_measured_by_its_content(self):
        payload = {"content": "<p>%s</p>" % ("word " * 200), "title": "T"}
        self.assertFalse(self.importer().is_thin_content(payload))
        self.assertTrue(self.importer().is_thin_content({"content": "<p>stub</p>"}))

    def test_markup_does_not_count_towards_the_length(self):
        markup = "<div class='ad'><span></span></div>" * 200
        self.assertTrue(self.importer().is_thin_content(markup))
