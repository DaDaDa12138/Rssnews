import datetime

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.reader.event_clustering import cluster_recent, cluster_story, compare_titles, normalize_title
from apps.reader.models import EventCluster, EventClusterMember, UserSubscription
from apps.rss_feeds.models import Feed, MStory


class EventClusteringTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("cluster-reader", password="pw")
        self.feed_a = Feed.objects.create(feed_address="https://a.example/rss", feed_title="A")
        self.feed_b = Feed.objects.create(feed_address="https://b.example/rss", feed_title="B")
        self.feed_c = Feed.objects.create(feed_address="https://c.example/rss", feed_title="C")
        UserSubscription.objects.create(user=self.user, feed=self.feed_a)
        self.client.defaults["HTTP_USER_AGENT"] = "cluster-test"

    def story(self, feed, guid, title, hours_ago=0):
        story = MStory(
            story_feed_id=feed.pk,
            story_guid=guid,
            story_title=title,
            story_date=timezone.now() - datetime.timedelta(hours=hours_ago),
            story_content="<p>body</p>",
        )
        story.save()
        return story

    def test_normalization_strips_markup_and_site_suffix(self):
        self.assertEqual(normalize_title("<b>Storm</b> hits coast - Example News"), "storm hits coast")

    def test_same_event_different_titles_cluster(self):
        first = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        result = cluster_story(second.story_hash)
        self.assertEqual(result["status"], "clustered")
        self.assertEqual(EventCluster.objects.count(), 1)
        self.assertEqual(EventClusterMember.objects.count(), 2)
        self.assertEqual(EventClusterMember.objects.get(story_hash=first.story_hash).cluster_id, result["cluster_id"])

    def test_similar_title_but_different_event_is_not_clustered(self):
        self.story(self.feed_a, "a1", "Apple announces a new iPhone")
        other = self.story(self.feed_b, "b1", "Apple recalls contaminated juice")
        self.assertEqual(cluster_story(other.story_hash)["status"], "no_match")
        self.assertEqual(EventCluster.objects.count(), 0)

    def test_same_feed_is_not_clustered(self):
        self.story(self.feed_a, "a1", "Severe storm hits the coast")
        other = self.story(self.feed_a, "a2", "Severe storm hits the coast")
        self.assertEqual(cluster_story(other.story_hash)["status"], "no_match")

    def test_outside_window_is_not_clustered(self):
        self.story(self.feed_a, "a1", "Severe storm hits the coast", hours_ago=100)
        other = self.story(self.feed_b, "b1", "Severe storm hits the coast")
        self.assertEqual(cluster_story(other.story_hash)["status"], "no_match")

    def test_idempotent_and_recent_batch(self):
        self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        self.assertEqual(cluster_story(second.story_hash)["status"], "clustered")
        self.assertEqual(cluster_story(second.story_hash)["status"], "already_clustered")
        self.assertEqual(cluster_recent(limit=20)["checked"], 1)

    def test_api_filters_members_to_authorized_feeds(self):
        first = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        third = self.story(self.feed_c, "c1", "Severe storm hits the coast now")
        cluster_story(second.story_hash)
        cluster_story(third.story_hash)
        self.client.force_login(self.user)
        response = self.client.get(reverse("event-cluster", args=[first.story_hash]))
        self.assertEqual(response.status_code, 200)
        data = response.json()["cluster"]
        self.assertEqual(data["story_count"], 1)
        self.assertEqual(data["source_count"], 1)
        self.assertEqual(data["representative"]["story_hash"], first.story_hash)
        self.assertEqual([item["story_hash"] for item in data["members"]], [first.story_hash])

    def test_api_requires_login_and_feature_flag(self):
        story = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        self.assertEqual(self.client.get(reverse("event-cluster", args=[story.story_hash])).status_code, 403)
        self.client.force_login(self.user)
        with override_settings(EVENT_CLUSTERING_ENABLED=False):
            self.assertEqual(self.client.get(reverse("event-cluster", args=[story.story_hash])).status_code, 404)

    def test_api_returns_null_when_story_has_no_cluster(self):
        story = self.story(self.feed_a, "a1", "A lonely story")
        self.client.force_login(self.user)
        response = self.client.get(reverse("event-cluster", args=[story.story_hash]))
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["cluster"])

    @override_settings(EVENT_CLUSTERING_ENABLED=False)
    def test_disabled_flag_stops_new_clusters(self):
        self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        self.assertEqual(cluster_story(second.story_hash)["status"], "disabled")
        self.assertEqual(EventCluster.objects.count(), 0)

    def test_task_clusters_recent_stories(self):
        self.story(self.feed_a, "a1", "Severe storm hits the coast")
        self.story(self.feed_b, "b1", "Severe storm hits coast")
        from apps.reader.tasks import ClusterRecentStories

        result = ClusterRecentStories()
        self.assertGreaterEqual(result["clustered"], 1)

    def test_labeled_pairs_keep_precision_before_recall(self):
        positives = [
            ("Severe storm hits the coast", "Severe storm hits coast"),
            ("Apple unveils new iPhone at event", "Apple announces new iPhone"),
            ("OpenAI releases GPT-5", "OpenAI launches GPT-5 model"),
            ("地震袭击日本东部沿海", "日本东部沿海发生地震"),
            ("SpaceX launches Starship test flight", "SpaceX Starship test flight lifts off"),
            ("央行宣布降息", "中国人民银行宣布下调利率"),
        ]
        negatives = [
            ("Apple announces new iPhone", "Apple recalls contaminated juice"),
            ("Storm hits the coast", "Storm hits the mountains"),
            ("OpenAI releases GPT-5", "Google releases Gemini 3"),
            ("地震袭击日本", "台风袭击日本"),
            ("Tesla cuts prices in China", "Tesla opens factory in China"),
            ("Election results delayed", "Election results announced"),
        ]
        for left, right in positives:
            self.assertTrue(compare_titles(left, right)[0], (left, right))
        for left, right in negatives:
            self.assertFalse(compare_titles(left, right)[0], (left, right))

    def test_compare_titles_returns_explainable_reason(self):
        accepted, score, reason = compare_titles("Storm hits the coast", "Storm hits coast")
        self.assertTrue(accepted)
        self.assertGreater(score, 0.5)
        self.assertIn("jaccard", reason)
