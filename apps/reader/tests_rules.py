import datetime

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from apps.reader.models import FeedRule
from apps.reader.rules import apply_rules
from apps.rss_feeds.models import MStory


class FeedRuleMatchTests(TestCase):
    def story(self, **overrides):
        fields = {
            "story_hash": "1:abc",
            "story_feed_id": 1,
            "story_title": "A quiet week in the markets",
            "story_permalink": "https://example.com/markets",
            "story_author_name": "Ada",
            "story_content": "<p>Stocks drifted sideways.</p>",
            "story_date": timezone.now(),
        }
        fields.update(overrides)
        return MStory(**fields)

    def rule(self, **overrides):
        fields = {"field": "title", "operator": "contains", "value": "markets", "action": "mark_read"}
        fields.update(overrides)
        return FeedRule(**fields)

    def test_contains_is_case_insensitive(self):
        self.assertTrue(self.rule().matches(self.story()))

    def test_startswith_anchors_at_the_beginning(self):
        self.assertFalse(self.rule(operator="startswith", value="markets").matches(self.story()))
        self.assertTrue(self.rule(operator="startswith", value="a quiet").matches(self.story()))

    def test_equals_ignores_surrounding_space(self):
        self.assertTrue(self.rule(operator="equals", value="  a quiet week in the markets ").matches(self.story()))

    def test_regex_matches_and_survives_a_bad_pattern(self):
        self.assertTrue(self.rule(operator="regex", value=r"quiet\s+week").matches(self.story()))
        self.assertFalse(self.rule(operator="regex", value="(unclosed").matches(self.story()))

    def test_author_and_url_fields(self):
        self.assertTrue(self.rule(field="author", value="ada").matches(self.story()))
        self.assertTrue(self.rule(field="url", value="example.com/markets").matches(self.story()))
        self.assertFalse(self.rule(field="author", value="grace").matches(self.story()))

    def test_content_field_decodes_bytes(self):
        story = self.story(story_content="<p>Stocks drifted sideways.</p>".encode("utf-8"))
        self.assertTrue(self.rule(field="content", value="drifted").matches(story))


class ApplyRulesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("rule-owner", password="x")

    def test_tag_rule_appends_once(self):
        MStory.objects.create(
            story_hash="1:tagged",
            story_guid="guid-tagged",
            story_feed_id=1,
            story_title="Weekly roundup",
            story_content="<p>text</p>",
            story_date=timezone.now(),
        )
        FeedRule.objects.create(
            user=self.user, field="title", operator="contains", value="roundup",
            action="tag", action_value="digest",
        )
        first = apply_rules(user=self.user)
        self.assertEqual(sum(first.values()), 1)

        story = MStory.objects.get(story_guid="guid-tagged")
        self.assertEqual(story.story_tags, ["digest"])

        # A second run must not duplicate the tag.
        second = apply_rules(user=self.user)
        self.assertEqual(sum(second.values()), 0)
        self.assertEqual(MStory.objects.get(story_guid="guid-tagged").story_tags, ["digest"])

    def test_inactive_rule_is_skipped(self):
        FeedRule.objects.create(
            user=self.user, field="title", value="anything", action="mark_read", active=False
        )
        self.assertEqual(apply_rules(user=self.user), {})

    def test_stories_outside_the_window_are_ignored(self):
        old = timezone.now() - datetime.timedelta(days=30)
        MStory.objects.create(
            story_hash="1:old", story_guid="guid-old", story_feed_id=1, story_title="old news",
            story_content="<p>x</p>", story_date=old,
        )
        FeedRule.objects.create(user=self.user, field="title", value="old news", action="tag", action_value="x")
        self.assertEqual(sum(apply_rules(user=self.user).values()), 0)

    def test_tag_rule_without_a_value_changes_nothing(self):
        MStory.objects.create(
            story_hash="1:untagged", story_guid="guid-untagged", story_feed_id=1, story_title="headline",
            story_content="<p>x</p>", story_date=timezone.now(),
        )
        FeedRule.objects.create(user=self.user, field="title", value="headline", action="tag")
        self.assertEqual(sum(apply_rules(user=self.user).values()), 0)
