"""R15 app-shell contracts: one navigation, valid landmarks, durable links."""

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.reader.models import AIDigest


class AppShellTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("shell-user", password="pw")
        self.client.force_login(self.user)

    def test_briefs_workspace_uses_one_main_and_the_shared_rail(self):
        response = self.client.get(reverse("briefs-workspace"), HTTP_USER_AGENT="Mozilla/5.0")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertEqual(html.count("<main"), 1)
        self.assertIn('class="NB-app-shell"', html)
        self.assertIn('id="NB-rail"', html)
        self.assertIn('id="NB-app-content"', html)
        self.assertNotIn("<main class=\"NB-briefs-workspace\"", html)

    def test_brief_page_keeps_the_shell_and_valid_landmarks(self):
        digest = AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            overview="An issue.",
            sections=[],
            story_count=1,
            status="done",
        )
        response = self.client.get(reverse("ai-brief-page", args=[digest.pk]), HTTP_USER_AGENT="Mozilla/5.0")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertEqual(html.count("<main"), 1)
        self.assertIn('class="NB-app-shell"', html)
        self.assertIn('class="NB-brief-page"', html)

    def test_reader_without_a_trailing_slash_renders_instead_of_404(self):
        response = self.client.get("/reader", HTTP_USER_AGENT="Mozilla/5.0")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "NB-layout")

    def test_notification_panel_is_labelled_and_connected(self):
        response = self.client.get(reverse("briefs-workspace"), HTTP_USER_AGENT="Mozilla/5.0")
        html = response.content.decode()
        self.assertIn('aria-controls="NB-app-notifications"', html)
        self.assertIn('id="NB-app-notifications"', html)
        self.assertIn('role="dialog"', html)

    def test_mobile_sheet_links_saved_without_a_trailing_slash(self):
        # The reader only recognises /saved; /saved/ bounces to the home view.
        html = open("templates/reader/feeds_skeleton.xhtml", encoding="utf-8").read()
        self.assertIn('href="/saved" data-sheet-action="saved"', html)
        self.assertNotIn('href="/saved/" data-sheet-action="saved"', html)
        js = open("media/js/newsblur/views/mobile_sheet.js", encoding="utf-8").read()
        self.assertIn("window.location.href = '/saved';", js)
        self.assertNotIn("window.location.href = '/saved/';", js)

    def test_mobile_rail_shows_five_primary_destinations_and_hides_secondary(self):
        css = open("media/css/reader/modern.css", encoding="utf-8").read()
        self.assertIn('#NB-rail .NB-rail-item[data-rail-action="saved"] {', css)
        self.assertIn('#NB-rail .NB-rail-item[data-rail-action="topics"],', css)
        self.assertIn('#NB-rail .NB-rail-item[data-rail-action="research"],', css)
        self.assertIn('#NB-rail .NB-rail-item[data-rail-action="knowledge"],', css)
        self.assertNotIn('#NB-rail .NB-rail-item[data-rail-action="saved"] { display: none; }', css)

    def test_story_pane_does_not_stack_above_its_own_rows(self):
        # core/03-story-titles.css raises the pane to z-index:10. When the pane
        # sits in normal flow that stacking context swallowed every title hit,
        # so taps opened nothing. The modern shell must opt the pane back out.
        css = open("media/css/reader/modern.css", encoding="utf-8").read()
        self.assertIn("#story_titles { z-index: auto; }", css)

    def test_feedbar_paints_above_dashboard_modules(self):
        css = open("media/css/reader/modern.css", encoding="utf-8").read()
        self.assertIn(".NB-feedbar { position: relative; z-index: 20; }", css)

    def test_schedule_editor_preserves_an_unlisted_timezone(self):
        js = open("media/js/newsblur/views/saved_searches_view.js", encoding="utf-8").read()
        self.assertIn("<option>Asia/Tokyo</option>", js)
        self.assertIn("$timezone.append($('<option>').val(item.timezone).text(item.timezone));", js)

    def test_tablet_reader_uses_the_sidebar_drawer(self):
        # At 1024 the three panes left the article a strip; the shell switches to
        # a two-pane reading layout and keeps the feed list behind a drawer.
        css = open("media/css/reader/modern.css", encoding="utf-8").read()
        js = open("media/js/newsblur/views/toolbar_view.js", encoding="utf-8").read()
        self.assertIn("@media (min-width: 769px) and (max-width: 1100px)", css)
        self.assertIn(".left-pane {", css)
        self.assertIn("transform: translateX(-104%);", css)
        self.assertIn("is_sidebar_drawer", js)
        self.assertIn("max-width: 1100px", js)
