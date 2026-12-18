from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


ROOT = Path(settings.BASE_DIR)


def read(relative):
    return (ROOT / relative).read_text(encoding="utf-8")


class R27UIRegressionTests(SimpleTestCase):
    def test_digest_documents_have_separate_views(self):
        js = read("media/js/newsblur/reader/reader_ai_digest.js")
        for needle in (
            "this.$preview =",
            "this.$preview_content =",
            "this.$active_view =",
            "this.$history_detail =",
            "this.active_result_id =",
            "this.history_result =",
            "this.history_digest_id =",
            "this.history_request_id =",
            "this.stream_epoch =",
            "show_preview_error: function",
            "show_history_error: function",
            "show_new_workspace: function",
        ):
            self.assertIn(needle, js)
        self.assertIn("render_result: function (payload, $target, options)", js)
        self.assertIn("options.history", js)
        self.assertIn("this.history_result = payload", js)
        self.assertIn("this.$el.addClass('NB-digest-has-result')", js)
        self.assertIn("parse_server_time: function", js)
        self.assertIn("format_citations: function", js)

    def test_digest_export_is_one_document_and_never_empty(self):
        js = read("media/js/newsblur/reader/reader_ai_digest.js")
        self.assertIn("markdown: function (scope)", js)
        self.assertIn("citation_index: function (payload)", js)
        self.assertIn("cited_stories", js)
        self.assertIn("var items = payload.items || [];", js)
        self.assertIn("lines.push('## ' + gettext('Articles'));", js)
        self.assertIn("can_export ? null : 'disabled'", js)
        self.assertIn("data-doc-scope", js)
        self.assertIn("var digest_id = $row.attr('data-digest-id');", js)
        self.assertNotIn("self.load_source(body, $detail, $row);", js)
        self.assertIn("render_source_error: function", js)
        self.assertIn("Nothing was retried", js)
        self.assertNotIn("load_source: function", js)
        self.assertNotIn("this.load_source(", js)

    def test_regenerate_is_truthfully_preview_again(self):
        js = read("media/js/newsblur/reader/reader_ai_digest.js")
        self.assertIn("self.preview(); });", js)
        self.assertIn("gettext('Preview again')", js)
        self.assertNotIn("self.generate(true)", js)
        self.assertIn("NB-digest-history-open", js)
        self.assertIn("Make every digest button keyboard-operable explicitly", js)
        self.assertIn("self.history_focus_id = return_id", js)
        self.assertIn("find('.NB-digest-history-back').first().focus()", js)

    def test_grid_columns_are_automatic_but_density_is_explicit(self):
        view = read("media/js/newsblur/views/story_titles_view.js")
        self.assertNotIn("addClass('NB-grid-columns-'", view)
        self.assertIn("NB-grid-height-' + height", view)
        popover = read("media/js/newsblur/views/story_options_popover.js")
        self.assertNotIn("NB-options-grid-columns", popover)
        self.assertIn("Story Layout - Grid", popover)
        css = read("media/css/reader/r25.css")
        self.assertIn("@container story-titles (min-width: 560px)", css)
        self.assertIn("@container story-titles (min-width: 1800px)", css)
        self.assertIn("@container story-titles (min-width: 2000px)", css)
        self.assertIn("NB-grid-height-l .NB-grid-card .NB-storytitles-content-preview", css)
        self.assertIn("NB-grid-height-xl .NB-grid-card .NB-storytitles-title", css)
        modern = read("media/css/reader/modern.css")
        self.assertIn(".content-pane:not(:has(> #story_titles.NB-layout-grid))", modern)

    def test_cancelled_digest_renders_a_document_not_a_placeholder(self):
        js = read("media/js/newsblur/reader/reader_ai_digest.js")
        self.assertIn("this.run_feed_count = ids.length", js)
        self.assertIn("this.run_story_count =", js)
        self.assertIn("status: 'cancelled'", js)
        self.assertIn("var cancelled_digest = event.digest || {", js)
        self.assertIn("this.deliver_active_result(cancelled_digest);", js)
        self.assertIn("feed_count: this.run_feed_count", js)
        self.assertIn("window_hours: this.run_window_hours", js)
        self.assertIn("payload.feed_count != null ? payload.feed_count : this.run_feed_count", js)

    def test_home_briefs_and_progress_have_accessible_names(self):
        dashboard = read("templates/reader/dashboard.xhtml")
        self.assertIn('aria-label="{% trans \'Open brief\' %}', dashboard)
        self.assertIn("{% trans \"Brief\" %}", dashboard)
        feeds = read("templates/reader/feeds_skeleton.xhtml")
        self.assertIn('class="NB-progress-bar" role="progressbar" aria-label="{% trans \'Fetching your feeds\' %}"', feeds)
        po = read("locale/zh_Hans/LC_MESSAGES/django.po")
        self.assertIn('msgid "Open brief"', po)
        self.assertIn('msgstr "打开简报"', po)
        djangojs = read("locale/zh_Hans/LC_MESSAGES/djangojs.po")
        for msgid in ("Cancelling…", "Text appears here as the model writes it. You can leave this page and come back.",
                      "The source analysis failed. Nothing was retried.", "Jump to latest"):
            self.assertIn('msgid "%s"' % msgid, djangojs)
        self.assertIn("已取消", djangojs)


from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from apps.reader.models import AIDigest


class R27DigestHistoryTests(TestCase):
    def test_history_payload_keeps_partial_flag(self):
        user = get_user_model().objects.create_user(username="r27-partial", password="x")
        AIDigest.objects.create(
            user=user, window_hours=24, feed_ids=[1],
            options={"partial": True}, overview="partial", status="done",
        )
        self.client.force_login(user)
        self.client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (r27 test)"
        response = self.client.get("/reader/ai/digest/history/")
        self.assertEqual(response.status_code, 200)
        rows = response.json()["digests"]
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["partial"])
