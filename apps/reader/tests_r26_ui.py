from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


ROOT = Path(settings.BASE_DIR)


def read(relative):
    return (ROOT / relative).read_text(encoding="utf-8")


class R26UIRegressionTests(SimpleTestCase):
    def test_grid_browsing_never_renders_inline_detail(self):
        js = read("media/js/newsblur/views/story_title_view.js")
        self.assertIn("if (this.options.is_list || this.options.is_magazine)", js)
        self.assertNotIn("if (this.options.is_list || this.options.is_grid || this.options.is_magazine)", js)
        self.assertIn("if (_.contains(['list'], story_layout))", js)
        grid_template = js.split("grid_template: _.template", 1)[1].split("magazine_template", 1)[0]
        self.assertNotIn('NB-story-detail', grid_template)
        reader = read("media/js/newsblur/reader/reader.js")
        self.assertIn("Entering grid: clear the legacy reading selection", reader)
        self.assertIn("this.active_story.set('selected', false", reader)

    def test_grid_container_queries_keep_readable_card_width(self):
        css = read("media/css/reader/r25.css")
        self.assertIn("container-type: inline-size", css)
        self.assertIn("@container story-titles (min-width: 860px)", css)
        self.assertIn("@container story-titles (min-width: 1800px)", css)
        self.assertIn("aspect-ratio: 16 / 9", css)
        self.assertIn("object-fit: cover", css)
        self.assertIn("#story_titles.NB-layout-grid .NB-grid-card-actions", css)
        self.assertIn("position: static", css)
        self.assertIn("NB-grid-card-icon-read", css)
        js = read("media/js/newsblur/views/story_title_view.js")
        self.assertIn("NB-grid-card-read", js)
        self.assertIn("click_read", js)

    def test_digest_identity_preview_epoch_and_source_budget(self):
        js = read("media/js/newsblur/reader/reader_ai_digest.js")
        for needle in (
            "preview_epoch",
            "viewed_digest_id",
            "active_result",
            "history_request_id",
            "storage_key: function",
            "request_id !== self.history_request_id",
            "analyze_source: function",
            "var digest_id = $row.attr('data-digest-id');",
            "this.stream_source(feed_id, $detail, $row, digest_id);",
            "preview_expired: function",
            "cancel_requested",
            "event.seq <= (this.last_seq || 0)",
            "NB-digest-setup",
        ):
            self.assertIn(needle, js)
        # Expansion is local; the explicit analysis button is the only path to a
        # source-level AI request.
        self.assertIn("this.render_source_detail($detail, section.line || '', section);", js)
        self.assertIn("NB-digest-source-analyze", js)
        self.assertIn("window.confirm(gettext('This requests a separate AI summary", js)

    def test_digest_tabs_and_single_primary_action(self):
        js = read("media/js/newsblur/reader/reader_ai_digest.js")
        self.assertIn("data-digest-tab': 'new'", js)
        self.assertIn("data-digest-tab': 'history'", js)
        self.assertIn("aria-controls': 'NB-digest-main'", js)
        self.assertIn("this.$preview =", js)
        self.assertIn("this.$history_detail =", js)
        self.assertNotIn("NB-digest-history-button", js)
        self.assertIn("this.$setup", js)

    def test_shell_routes_are_unique_and_knowledge_wins(self):
        js = read("media/js/newsblur/views/app_shell.js")
        knowledge = js.index("path.indexOf('/saved/knowledge') === 0")
        saved = js.index("path.indexOf('/saved') === 0")
        self.assertLess(knowledge, saved)
        self.assertIn("params.get('research') === 'history'", js)
        self.assertIn("params.get('topics') === '1'", js)
        rail = read("media/js/newsblur/views/rail_view.js")
        self.assertIn("base-label", rail)
        self.assertIn("$item.attr('aria-label', $item.data('base-label') + ' (' + count + ')')", rail)
        css = read("media/css/reader/r25.css")
        self.assertIn("body.NB-rail-collapsed #NB-rail .NB-rail-badge", css)

    def test_home_has_no_empty_placeholder_and_reflows(self):
        template = read("templates/reader/dashboard.xhtml")
        self.assertIn("{% if dashboard_rivers_right %}", template)
        self.assertIn("{% if dashboard_rivers_left %}", template)
        css = read("media/css/reader/r25.css")
        self.assertIn("body:not(.NB-show-reader):has(#NB-home) .left-pane", css)
        self.assertIn("repeat(auto-fit, minmax(min(100%, 260px), 1fr))", css)
        self.assertIn("body:not(.NB-show-reader):has(#NB-home) .NB-pane-resizer-x", css)

    def test_statistics_handles_missing_canvas_and_empty_data(self):
        js = read("media/js/newsblur/reader/reader_statistics.js")
        self.assertIn("if (!plot || !plot.getContext || typeof Chart === 'undefined')", js)
        self.assertIn("No chart data is available yet.", js)
        self.assertIn("_.max(data.story_hours_history) || 0", js)

    def test_r26_chinese_catalog_compiled(self):
        po = read("locale/zh_Hans/LC_MESSAGES/djangojs.po")
        for msgid in ("24h", "Brief settings", "Analyze this source", "No chart data is available yet.",
                      "Estimated to send", "Sources (%(count)s)", "Completed"):
            self.assertIn('msgid "%s"' % msgid, po)
        self.assertTrue((ROOT / "locale/zh_Hans/LC_MESSAGES/djangojs.mo").exists())
        self.assertIn("摘要设置", po)
        self.assertIn("预计发送", po)

    def test_shared_page_header_and_digest_history_layout(self):
        template = read("templates/reader/app_shell.xhtml")
        self.assertNotIn("NB-app-crumb", template)
        self.assertNotIn("NB-app-section", template)
        css = read("media/css/reader/r25.css")
        self.assertIn(".NB-app-topbar {", css)
        self.assertIn("box-sizing: border-box;", css)
        self.assertIn("height: 56px;", css)
        self.assertIn(".NB-digest-page.NB-digest-history-mode .NB-digest-picker", css)
        self.assertIn(".NB-digest-page.NB-digest-history-mode .NB-digest-setup", css)
        self.assertIn(".NB-digest-config-toggle", css)

    def test_grid_selected_rule_and_toolbar_search_slot(self):
        css = read("media/css/reader/grid.css")
        self.assertNotIn(".NB-story-title-container.NB-selected", css)
        r25 = read("media/css/reader/r25.css")
        self.assertIn("max-width: 1039px", r25)
        self.assertIn("#story_taskbar .NB-toolbar-search-workspace", r25)

    def test_a11y_labels_and_favicon_alt(self):
        template = read("templates/reader/feeds_skeleton.xhtml")
        self.assertIn('title="{% trans \'Feed original view\' %}"', template)
        self.assertIn('title="{% trans \'Story original view\' %}"', template)
        self.assertIn('aria-label="{% trans \'Previous story\' %}"', template)
        self.assertIn('NB-taskbar-nav" role="presentation"', template)
        self.assertIn('aria-label="{% trans \'Collapse sidebar\' %}"', template)
        self.assertIn('aria-label="{% trans \'Manage\' %}"', template)
        self.assertIn('class="segmented-control" role="presentation"', template)
        self.assertIn('<img class="NB-feeds-header-icon" src="" alt="" />', template)
        jquery = read("media/js/vendor/jquery.newsblur.js")
        self.assertIn("alt: options.alt || ''", jquery)
        digest = read("media/js/newsblur/reader/reader_ai_digest.js")
        self.assertIn("'aria-label': interpolate(gettext('Include %(feed)s')", digest)
        self.assertIn("'aria-label': interpolate(gettext('Include folder %(folder)s')", digest)
        self.assertIn("this.invalidate_preview();", digest)
        self.assertIn('aria-label=\"<%- gettext(\"Mark all as read\") %>\"', read("media/js/newsblur/views/feed_title_view.js"))
        self.assertIn('aria-label=\"<%- gettext(\"Mark folder as read\") %>\"', read("media/js/newsblur/views/story_titles_header_view.js"))
