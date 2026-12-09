"""Two defects that only showed up in the production logs.

hellogithub.com was permanently marked as a banned page because the ban list was
matched as a plain substring of the whole feed link, and "hellogithub.com"
contains "github.com". The feed then carried a page exception forever and every
story logged "Feed has no original page: Banned".

nikkei.com sends image src values whose last path segment is the literal string
"undefined" (their own JavaScript builds the URL). Those were stored, requested
through /imageproxy, and answered 404 on every reader page.

apps/rss_feeds/tests_page_and_images.py
"""

from django.test import SimpleTestCase

from apps.rss_feeds.models import MStory, is_placeholder_image_url
from apps.rss_feeds.page_importer import is_broken_page_url
from utils.story_functions import strip_placeholder_images


class BrokenPageUrlTests(SimpleTestCase):
    def test_a_hostname_that_merely_contains_a_banned_domain_is_not_banned(self):
        self.assertFalse(is_broken_page_url("https://hellogithub.com/?sort_by=featured"))
        self.assertFalse(is_broken_page_url("https://notgithub.com/feed"))
        self.assertFalse(is_broken_page_url("https://myespn.com/news"))

    def test_banned_domains_and_their_subdomains_are_still_banned(self):
        self.assertTrue(is_broken_page_url("https://github.com/octocat"))
        self.assertTrue(is_broken_page_url("https://gist.github.com/octocat/1"))
        self.assertTrue(is_broken_page_url("https://www.nytimes.com/section/world"))
        self.assertTrue(is_broken_page_url("http://espn.com/nba"))

    def test_bare_entries_stay_hostname_substrings(self):
        self.assertTrue(is_broken_page_url("https://www.rankexploits.com/"))
        self.assertFalse(is_broken_page_url("https://example.com/rankexploits"))

    def test_scheme_less_and_empty_links(self):
        self.assertTrue(is_broken_page_url("github.com/octocat"))
        self.assertTrue(is_broken_page_url("www.twitter.com/octocat"))
        self.assertFalse(is_broken_page_url(""))
        self.assertFalse(is_broken_page_url(None))


class PlaceholderImageUrlTests(SimpleTestCase):
    def test_javascript_placeholders_are_recognised(self):
        self.assertTrue(
            is_placeholder_image_url("https://www.nikkei.com/article/DGXZQOCD291PQ029112026000000/undefined")
        )
        self.assertTrue(is_placeholder_image_url("https://example.com/a/null"))
        self.assertTrue(is_placeholder_image_url("https://example.com/a/NONE"))
        self.assertTrue(is_placeholder_image_url("https://example.com/a/NaN"))

    def test_real_image_urls_are_kept(self):
        self.assertFalse(is_placeholder_image_url("https://example.com/a/photo.jpg"))
        self.assertFalse(is_placeholder_image_url("https://example.com/undefined/a.jpg"))
        self.assertFalse(is_placeholder_image_url(""))
        self.assertFalse(is_placeholder_image_url(None))

    def test_extraction_drops_the_placeholder_and_keeps_the_real_image(self):
        story = MStory(
            story_permalink="https://www.nikkei.com/article/DGXZQO3988268007122026000000/",
            story_content=(
                '<p><img src="https://article-image-ix.nikkei.com/real.jpg"></p>'
                '<p><img src="https://www.nikkei.com/article/DGXZQO3988268007122026000000/undefined"></p>'
            ),
        )
        urls = story.extract_image_urls(force=True)
        self.assertEqual(urls, ["https://article-image-ix.nikkei.com/real.jpg"])

    def test_a_story_with_only_placeholders_extracts_nothing(self):
        story = MStory(
            story_permalink="https://www.nikkei.com/article/x/",
            story_content='<p><img src="https://www.nikkei.com/article/x/undefined"></p>',
        )
        self.assertIn(story.extract_image_urls(force=True), (None, []))


class PlaceholderImageTagTests(SimpleTestCase):
    def test_the_placeholder_img_tag_is_removed_from_story_content(self):
        html = (
            '<p>before</p><img alt="undefined" '
            'src="https://www.nikkei.com/article/DGXZQOUC017RC001122026000000/undefined" /><p>after</p>'
        )
        self.assertEqual(strip_placeholder_images(html), "<p>before</p><p>after</p>")

    def test_real_images_and_lookalike_paths_survive(self):
        html = '<img src="https://example.com/a.jpg"><img src="https://example.com/undefined/a.jpg">'
        self.assertEqual(strip_placeholder_images(html), html)

    def test_empty_and_none_content(self):
        self.assertEqual(strip_placeholder_images(""), "")
        self.assertIsNone(strip_placeholder_images(None))
