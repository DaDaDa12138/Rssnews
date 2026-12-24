from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


ROOT = Path(settings.BASE_DIR)


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


class R53ReaderIdentityTests(SimpleTestCase):
    def test_translation_uses_the_selected_story_in_split_view(self):
        js = read("media/js/newsblur/views/translation_view.js")
        self.assertIn(".NB-feed-story.NB-selected .NB-feed-story-content:visible", js)
        self.assertIn("var $selected = $('.NB-feed-story.NB-selected').first();", js)
        self.assertIn("$selected.find('.NB-ai-summary[data-story-hash]')", js)

    def test_grid_reader_exposes_the_rendered_story_identity(self):
        js = read("media/js/newsblur/views/grid_reader_view.js")
        self.assertIn("data-story-hash", js)
        self.assertIn("data-story-feed-id", js)
        self.assertIn("data-content-mode", js)
