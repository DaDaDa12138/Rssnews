from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


ROOT = Path(settings.BASE_DIR)


def read(relative):
    return (ROOT / relative).read_text(encoding="utf-8")


class R28UISourceTests(SimpleTestCase):
    def test_source_heads_are_native_disclosure_buttons(self):
        js = read("media/js/newsblur/reader/reader_ai_digest.js")
        self.assertIn("$.make('button', {", js)
        self.assertIn("className: 'NB-digest-source-head'", js)
        self.assertIn("'aria-expanded': 'false', 'aria-controls': detail_id", js)
        self.assertIn("id: detail_id, className: 'NB-digest-source-detail NB-hidden'", js)
        self.assertNotIn("className: 'NB-digest-source-head', tabindex: 0", js)
        self.assertNotIn("'keydown', '.NB-digest-source-head'", js)
        self.assertIn("$head.attr('aria-expanded', 'true')", js)
        self.assertIn("$head.attr('aria-expanded', 'false')", js)

    def test_tabs_support_roving_focus_keys(self):
        js = read("media/js/newsblur/reader/reader_ai_digest.js")
        self.assertIn("e.key !== 'Home' && e.key !== 'End'", js)
        self.assertIn("e.key === 'Home' ? 0", js)
        self.assertIn(".attr('aria-selected', active ? 'true' : 'false')", js)
        self.assertIn(".attr('tabindex', active ? '0' : '-1')", js)
        self.assertIn("self.$el.find('.NB-digest-tab')", js)
        self.assertNotIn("self.$('.NB-digest-tab')", js)

    def test_citation_links_have_a_visible_keyboard_target(self):
        css = read("media/css/reader/modern.css")
        self.assertIn(".NB-digest-citation:focus-visible", css)
        self.assertIn("min-width: 1.5em", css)
        self.assertIn("min-height: 1.5em", css)
        js = read("media/js/newsblur/reader/reader_ai_digest.js")
        self.assertIn("self.safe_url(story.permalink)", js)
        self.assertIn("gettext('source unavailable')", js)
        self.assertIn("The connection ended before the source result was confirmed. Nothing was retried.", js)
        self.assertIn("self.render_source_error($detail,", js)
        self.assertIn("Nothing was retried.'), section)", js)
        self.assertIn("this.render_source_detail($detail, (section && section.line) || '', section || {})", js)
        self.assertIn("Retry runs this digest again as a new AI request and may use your AI budget. Continue?", js)
        self.assertIn("$row.data('retrying', true)", js)

    def test_markdown_exports_the_real_window_and_run_configuration(self):
        js = read("media/js/newsblur/reader/reader_ai_digest.js")
        self.assertIn("var run_window = payload.window_hours != null ? payload.window_hours : this.run_window_hours;", js)
        self.assertIn("gettext('Window')", js)
        self.assertIn("gettext('%(hours)s hours')", js)
        self.assertIn("gettext('Sources') + ':** ' + clean(payload.feed_count)", js)
        self.assertIn("gettext('Stories') + ':** ' + clean(payload.story_count)", js)
        self.assertIn("gettext('Depth') + ':** ' + (depth_labels[run_options.depth] || clean(run_options.depth))", js)
        self.assertIn("gettext('Length') + ':** ' + (length_labels[run_options.length] || clean(run_options.length))", js)

    def test_running_history_refreshes_without_another_generation(self):
        js = read("media/js/newsblur/reader/reader_ai_digest.js")
        self.assertIn("this.history_has_running = false;", js)
        self.assertIn("self.history_has_running = _.filter(payload.digests, function (row) {", js)
        self.assertIn("if (!this.history_has_running || this.mode !== 'history' || this.history_detail) return;", js)
        self.assertIn("self.load_history(true);", js)
        self.assertIn("className: 'NB-digest-history-refresh'", js)
        self.assertIn("self.open_history_item(self.history_digest_id);", js)

    def test_digest_main_is_a_landmark_and_tabs_keep_their_control(self):
        js = read("media/js/newsblur/reader/reader_ai_digest.js")
        self.assertIn("this.$main = $.make('main', { className: 'NB-digest-main' });", js)
        self.assertIn("this.$main.attr({ id: 'NB-digest-main', 'aria-labelledby': 'NB-digest-tab-new' });", js)
        self.assertIn("role: 'tablist'", js)
        self.assertIn("role: 'tabpanel'", js)
