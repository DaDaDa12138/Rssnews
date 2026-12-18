from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from django.utils.translation import gettext, override


ROOT = Path(settings.BASE_DIR)


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


class R25DesignSystemTests(SimpleTestCase):
    def test_r25_palette_rail_and_stylesheet_order(self):
        tokens = read("media/css/reader/tokens.css")
        r25 = read("media/css/reader/r25.css")
        assets = read("newsblur_web/assets.yml")
        for token in (
            "--nb-bg: #F4F6F9", "--nb-surface: #FFFFFF", "--nb-surface-2: #F0F3F7",
            "--nb-border: #DCE3EB", "--nb-text: #182639", "--nb-text-2: #4F6076",
            "--nb-accent: #1765C1",
        ):
            self.assertIn(token, tokens)
        self.assertIn("--nb-rail-w: 184px", tokens)
        self.assertIn("--nb-rail-w: 60px", r25)
        self.assertIn("css/reader/modern.css", assets)
        self.assertIn("css/reader/r25.css", assets)
        self.assertLess(assets.index("css/reader/modern.css"), assets.index("css/reader/r25.css"))
        self.assertNotIn("!important", r25)

    def test_shared_rail_is_grouped_collapsible_and_keeps_all_destinations(self):
        rail = read("templates/reader/_app_rail.xhtml")
        self.assertIn("NB-rail-collapse", rail)
        self.assertIn("NB-rail-group-label", rail)
        self.assertIn('aria-label="{% trans "NewsBlur navigation" %}"', rail)
        for action in (
            "dashboard", "all", "search", "topics", "briefs", "research",
            "saved", "knowledge", "digest", "add",
        ):
            self.assertIn('data-rail-action="%s"' % action, rail)
        self.assertIn('href="/folder/everything"', rail)
        self.assertIn('href="{% url "knowledge-page" %}"', rail)

    def test_grid_uses_main_pane_container_queries(self):
        r25 = read("media/css/reader/r25.css")
        self.assertIn("container-type: inline-size", r25)
        self.assertIn("@container story-titles (min-width: 600px)", r25)
        self.assertIn("repeat(2, minmax(0, 1fr))", r25)
        self.assertIn("repeat(3, minmax(0, 1fr))", r25)
        self.assertIn("repeat(4, minmax(0, 1fr))", r25)
        self.assertIn("repeat(5, minmax(0, 1fr))", r25)
        self.assertIn("repeat(6, minmax(0, 1fr))", r25)
        self.assertIn("aspect-ratio: 16 / 9", r25)
        self.assertIn(".NB-search-app,\n.NB-knowledge,\n.NB-briefs-workspace {\n    width: auto;\n    max-width: 100%;", r25)
        self.assertIn("object-fit: cover", r25)

    def test_toolbar_removes_global_translate_and_keeps_article_translate(self):
        feeds = read("templates/reader/feeds_skeleton.xhtml")
        sheet = read("media/js/newsblur/views/mobile_sheet.js")
        detail = read("media/js/newsblur/views/story_detail_view.js")
        translation = read("media/js/newsblur/views/translation_view.js")
        r25 = read("media/css/reader/r25.css")
        self.assertNotIn("NB-toolbar-translate", feeds)
        self.assertNotIn("NB-toolbar-translate", sheet)
        self.assertNotIn("data-sheet-action=\"translate\"", feeds)
        self.assertIn("NB-story-translate", detail)
        self.assertIn("NB-story-translate", translation)
        self.assertIn("#story_taskbar .NB-taskbar-view", r25)
        self.assertIn("display: none", r25)

    def test_digest_has_single_primary_action_and_direct_history_tabs(self):
        js = read("media/js/newsblur/reader/reader_ai_digest.js")
        self.assertIn("this.$preview", js)
        self.assertIn("this.$history_detail", js)
        self.assertIn("data-digest-tab': 'new'", js)
        self.assertIn("data-digest-tab': 'history'", js)
        self.assertIn("set_mode: function", js)
        self.assertIn("load_history: function", js)
        self.assertIn("aria-controls': 'NB-digest-main'", js)
        self.assertIn("ArrowRight", js)
        self.assertIn("if (this.mode === 'history') this.set_mode('new');", js)

    def test_home_prioritizes_reading_and_management_lives_in_preferences(self):
        dashboard = read("templates/reader/dashboard.xhtml")
        prefs = read("media/js/newsblur/reader/reader_preferences.js")
        r25 = read("media/css/reader/r25.css")
        self.assertIn('id="NB-dashboard-manage" style="display:none"', dashboard)
        self.assertIn("render_manage_module", dashboard)
        self.assertIn("NB-preference-manage-action", prefs)
        for action in ("statistics", "keyboard", "organizer", "mute", "trainer", "import"):
            self.assertIn("data-manage-action': '%s'" % action, prefs)
        self.assertIn("body:not(.NB-show-reader):has(#NB-home) .NB-pane-resizer-x", r25)

    def test_desktop_toolbar_uses_layout_popover_and_more_sheet(self):
        r25 = read("media/css/reader/r25.css")
        self.assertIn("#story_taskbar .NB-taskbar-layout", r25)
        self.assertIn(".NB-toolbar-actions .NB-toolbar-layout-toggle", r25)
        self.assertIn(".NB-toolbar-actions .NB-toolbar-more", r25)

    def test_archive_preview_prose_is_translated_in_chinese(self):
        source = read("apps/reader/archive_export.py")
        self.assertIn(
            'gettext("Only stories saved by you or present in your active subscriptions are included.")',
            source,
        )
        self.assertIn(
            'gettext("Article bodies are not included; public excerpts are optional.")',
            source,
        )
        with override("zh-hans"):
            self.assertEqual(
                gettext("Only stories saved by you or present in your active subscriptions are included."),
                "仅包含你收藏的文章或你当前订阅中的文章。",
            )
            self.assertEqual(
                gettext("Article bodies are not included; public excerpts are optional."),
                "不包含文章正文；公开摘要为可选项。",
            )
            self.assertEqual(
                gettext("Private notes, highlights, and personal tags are excluded."),
                "已排除私人笔记、划线和个人标签。",
            )
