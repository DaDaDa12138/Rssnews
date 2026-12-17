"""R24: the reader home and discoverable navigation contracts."""

import datetime

from django.contrib.auth.models import User
from django.test import TestCase

from apps.reader.models import AIDigest, SavedSearch, UserSubscription
from apps.reader.tests_greader import make_feed, make_story


class ReaderHomeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("r24-home", "r24@example.com", "r24-pass-123")
        self.feed = make_feed(title="Grid Desk", address="http://example.com/r24-feed.xml")
        self.sub = UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        self.story = make_story(
            self.feed,
            suffix="r24-home",
            title="Grid operators restore power",
            body="<p>Engineers restored the grid after the storm.</p>",
        )
        self.story.story_date = datetime.datetime(2026, 10, 3, 9, 0, 0)
        self.story.save()
        self.client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (X11; Linux x86_64) Chrome/126.0"
        self.client.force_login(self.user)

    def test_home_is_a_real_dashboard_with_an_honest_empty_state(self):
        response = self.client.get("/reader/", HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('class="NB-home"', html)
        self.assertIn('id="NB-home-search"', html)
        self.assertIn("No topics yet", html)
        self.assertIn("No briefs yet", html)
        self.assertEqual(response.context["home"]["subscription_count"], 1)
        self.assertEqual(response.context["home"]["topic_total"], 0)

    def test_home_lists_topics_recent_briefs_and_research_counts(self):
        SavedSearch.objects.create(
            user=self.user,
            name="Grid watch",
            query="grid",
            kind=SavedSearch.KIND_TOPIC,
            scope=SavedSearch.SCOPE_ALL,
            active=True,
        )
        brief = AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            overview="A brief about the restored grid.",
            sections=[],
            story_count=1,
            status="done",
        )
        AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            overview="A saved research answer.",
            sections=[],
            story_count=1,
            status="done",
            input_kind="research",
        )
        response = self.client.get("/reader/", HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("Grid watch", html)
        self.assertIn("A brief about the restored grid.", html)
        self.assertEqual(response.context["home"]["topic_total"], 1)
        self.assertEqual(response.context["home"]["research_count"], 1)
        self.assertEqual(response.context["home"]["recent_briefs"][0]["id"], brief.pk)

    def test_search_topics_mode_lists_only_this_users_topics(self):
        SavedSearch.objects.create(
            user=self.user,
            name="Grid watch",
            query="grid",
            kind=SavedSearch.KIND_TOPIC,
            scope=SavedSearch.SCOPE_ALL,
            active=True,
        )
        other = User.objects.create_user("r24-other", "other@example.com", "r24-pass-123")
        SavedSearch.objects.create(
            user=other,
            name="Other private topic",
            query="grid",
            kind=SavedSearch.KIND_TOPIC,
            scope=SavedSearch.SCOPE_ALL,
            active=True,
        )
        response = self.client.get("/search/?topics=1", HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertTrue(response.context["show_topics"])
        self.assertIn('id="NB-topics-panel"', html)
        self.assertIn("Grid watch", html)
        self.assertNotIn("Other private topic", html)

    def test_research_history_is_a_direct_search_route(self):
        response = self.client.get("/search/?research=history", HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(response.status_code, 200)
        self.assertIn('id="NB-research-history"', response.content.decode())

    def test_reader_exposes_version_identity_without_a_build_file(self):
        response = self.client.get("/reader/", HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('name="newsblur-version"', html)
        self.assertIn('name="newsblur-runtime-commit"', html)
        self.assertIn('name="newsblur-static-version"', html)
        self.assertIn('id="NB-rail"', html)
        self.assertTrue(response.context["build_identity"]["app_version"])

    def test_chinese_shared_controls_are_translated(self):
        response = self.client.get("/search/?topics=1", HTTP_ACCEPT_LANGUAGE="zh-hans")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("归档所选", html)
        self.assertIn("NewsBlur 导航", html)
        self.assertNotIn("Archive selected", html)

        knowledge = self.client.get("/saved/knowledge", HTTP_ACCEPT_LANGUAGE="zh-hans")
        self.assertEqual(knowledge.status_code, 200)
        html = knowledge.content.decode()
        self.assertIn("导出所选", html)
        self.assertIn("未选择文章", html)
        self.assertNotIn("Export selected", html)

        reader = self.client.get("/reader/", HTTP_ACCEPT_LANGUAGE="zh-hans")
        self.assertIn("跳到文章列表", reader.content.decode())
