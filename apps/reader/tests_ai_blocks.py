"""R14: block parsing keeps structure and drops untranslatable wrappers."""

import zlib

from django.test import TestCase
from django.utils import timezone

from apps.reader import ai_blocks
from apps.reader.models import MStory


class BlockParserTests(TestCase):
    def story(self, html):
        return MStory(
            story_feed_id=1,
            story_title="Title",
            story_content_z=zlib.compress(html.encode("utf-8")),
            story_guid="blocks",
            story_date=timezone.now(),
        )

    def test_headings_lists_quotes_code_and_links(self):
        blocks = ai_blocks.parse_blocks(self.story(
            '<h2>Heading</h2><p>First <a href="https://example.com/a">link</a>.</p>'
            '<ul><li>One</li><li>Two</li></ul><blockquote>Quote</blockquote>'
            '<pre><code>x = 1</code></pre>'
        ))
        self.assertEqual([block["type"] for block in blocks], [
            "heading", "paragraph", "list_item", "list_item", "quote", "code",
        ])
        self.assertEqual(blocks[0]["level"], 2)
        self.assertEqual(blocks[1]["links"][0]["href"], "https://example.com/a")
        self.assertEqual(blocks[-1]["text"], "x = 1")

    def test_table_rows_keep_cells(self):
        blocks = ai_blocks.parse_blocks(self.story(
            "<table><tr><th>Name</th><th>Value</th></tr><tr><td>A</td><td>1</td></tr></table>"
        ))
        self.assertEqual(blocks[0]["type"], "table_row")
        self.assertEqual(blocks[0]["cells"], ["Name", "Value"])
        self.assertEqual(blocks[1]["cells"], ["A", "1"])

    def test_scripts_and_images_do_not_become_text(self):
        blocks = ai_blocks.parse_blocks(self.story(
            '<script>alert(1)</script><p>Visible</p><img src="https://example.com/i.png" alt="cap">'
        ))
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["text"], "Visible")
        self.assertNotIn("alert", blocks[0]["text"])

    def test_code_blocks_are_not_translatable(self):
        blocks = ai_blocks.parse_blocks(self.story("<pre><code>x = 1</code></pre><p>Text</p>"))
        self.assertEqual([block["id"] for block in ai_blocks.translatable(blocks)], ["b2"])
