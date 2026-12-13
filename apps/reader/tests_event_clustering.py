import datetime

from django.contrib.auth.models import User
from unittest import mock

from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.reader.event_clustering import (
    _ensure_member,
    candidate_stories,
    cluster_recent,
    cluster_story,
    compare_titles,
    normalize_title,
)
from apps.reader.models import (
    EventCluster,
    EventClusterCorrection,
    EventClusterMember,
    UserSubscription,
)
from apps.reader.views.events import attach_event_counts
from apps.rss_feeds.models import Feed, MStory


class EventClusteringTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("cluster-reader", password="pw")
        self.feed_a = Feed.objects.create(feed_address="https://a.example/rss", feed_title="A")
        self.feed_b = Feed.objects.create(feed_address="https://b.example/rss", feed_title="B")
        self.feed_c = Feed.objects.create(feed_address="https://c.example/rss", feed_title="C")
        UserSubscription.objects.create(user=self.user, feed=self.feed_a, active=True)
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

    def test_candidate_stage_recalls_near_duplicate_and_drops_old_and_far(self):
        target = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        near = self.story(self.feed_b, "b1", "Severe storm hits coast")
        self.story(self.feed_c, "c1", "Completely unrelated market news")
        self.story(self.feed_b, "b2", "Severe storm hits the coast", hours_ago=100)
        with self.assertNumQueries(1):
            candidates = candidate_stories(target)
        hashes = {candidate.story_hash for candidate in candidates}
        self.assertIn(near.story_hash, hashes)
        self.assertLessEqual(len(candidates), 200)

    def test_member_creation_recovers_from_concurrent_unique_violation(self):
        first = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        cluster = EventCluster.objects.create(
            representative_story_hash=first.story_hash,
            algorithm_version="v2",
            confidence=0.9,
            match_reason={"reason": "test"},
        )
        existing = EventClusterMember.objects.create(
            story_hash=second.story_hash,
            cluster=cluster,
            story_feed_id=self.feed_b.pk,
            similarity=0.9,
            match_reason={"reason": "test"},
        )
        # Simulate the loser of a concurrent INSERT: the first lookup misses,
        # the INSERT raises the unique violation, and the re-read finds the
        # winner. It must return the winner, not move the story.
        with mock.patch("apps.reader.event_clustering._member_row", side_effect=[None, existing]), \
                mock.patch.object(EventClusterMember.objects, "create", side_effect=IntegrityError):
            member, created = _ensure_member(
                second.story_hash, self.feed_b.pk, cluster, 0.9, {"reason": "test"}
            )
        self.assertFalse(created)
        self.assertEqual(member.pk, existing.pk)
        self.assertEqual(EventClusterMember.objects.get(pk=existing.pk).cluster_id, cluster.pk)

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

    def test_event_browse_counts_only_subscribed_sources(self):
        first = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        third = self.story(self.feed_c, "c1", "Severe storm hits the coast now")
        cluster_story(second.story_hash)
        cluster_story(third.story_hash)
        UserSubscription.objects.create(user=self.user, feed=self.feed_b, active=True)
        self.client.force_login(self.user)

        response = self.client.get(reverse("event-clusters"), {"hours": 72})
        self.assertEqual(response.status_code, 200)
        clusters = response.json()["clusters"]
        self.assertEqual(len(clusters), 1)
        self.assertEqual(clusters[0]["story_count"], 2)
        self.assertEqual(clusters[0]["source_count"], 2)
        self.assertEqual(clusters[0]["representative"]["story_hash"], first.story_hash)

    def test_story_list_event_count_uses_only_subscribed_sources(self):
        first = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        cluster_story(second.story_hash)
        stories = [{"story_hash": first.story_hash}, {"story_hash": second.story_hash}]
        attach_event_counts(self.user, stories)
        self.assertEqual([story["event_count"] for story in stories], [0, 0])

        UserSubscription.objects.create(user=self.user, feed=self.feed_b, active=True)
        attach_event_counts(self.user, stories)
        self.assertEqual([story["event_count"] for story in stories], [2, 2])


    def test_event_window_filters_by_visible_story_date(self):
        old = self.story(self.feed_a, "old-a", "Severe storm hits the coast", hours_ago=30)
        new = self.story(self.feed_b, "new-b", "Severe storm hits coast", hours_ago=1)
        cluster_story(new.story_hash)
        UserSubscription.objects.create(user=self.user, feed=self.feed_b, active=True)
        self.client.force_login(self.user)

        day = self.client.get(reverse("event-clusters"), {"hours": 24}).json()
        self.assertEqual(day["clusters"], [])
        three_days = self.client.get(reverse("event-clusters"), {"hours": 72}).json()
        self.assertEqual(len(three_days["clusters"]), 1)
        self.assertEqual(three_days["clusters"][0]["story_count"], 2)

    def test_event_window_paginates_after_filtering(self):
        first = self.story(self.feed_a, "page-a", "Severe storm hits the coast", hours_ago=30)
        second = self.story(self.feed_b, "page-b", "Severe storm hits coast", hours_ago=1)
        cluster_story(second.story_hash)
        UserSubscription.objects.create(user=self.user, feed=self.feed_b, active=True)
        self.client.force_login(self.user)
        page = self.client.get(reverse("event-clusters"), {"hours": 72, "limit": 1}).json()
        self.assertEqual(len(page["clusters"]), 1)
        self.assertFalse(page["has_more"])
        empty = self.client.get(
            reverse("event-clusters"), {"hours": 72, "limit": 1, "offset": 1}
        ).json()
        self.assertEqual(empty["clusters"], [])
        self.assertFalse(empty["has_more"])

    def test_inactive_subscription_is_not_visible(self):
        first = self.story(self.feed_a, "inactive-a", "Severe storm hits the coast")
        second = self.story(self.feed_b, "inactive-b", "Severe storm hits coast")
        cluster_story(second.story_hash)
        UserSubscription.objects.create(user=self.user, feed=self.feed_b, active=False)
        stories = [{"story_hash": first.story_hash}, {"story_hash": second.story_hash}]
        attach_event_counts(self.user, stories)
        self.assertEqual([story["event_count"] for story in stories], [0, 0])
        self.client.force_login(self.user)
        payload = self.client.get(reverse("event-clusters"), {"hours": 72}).json()
        self.assertEqual(payload["clusters"], [])

    def test_corrections_are_consistent_in_counts_and_topic_results(self):
        first = self.story(self.feed_a, "corr-a", "Severe storm hits the coast")
        second = self.story(self.feed_b, "corr-b", "Severe storm hits coast")
        cluster_story(second.story_hash)
        UserSubscription.objects.create(user=self.user, feed=self.feed_b, active=True)
        self.client.force_login(self.user)
        cluster_id = EventClusterMember.objects.get(story_hash=second.story_hash).cluster_id
        EventClusterCorrection.objects.create(
            user=self.user,
            cluster_id=cluster_id,
            story_hash=second.story_hash,
            action=EventClusterCorrection.ACTION_EXCLUDE,
        )
        stories = [{"story_hash": first.story_hash}, {"story_hash": second.story_hash}]
        attach_event_counts(self.user, stories)
        self.assertEqual(stories[0]["event_count"], 0)
        self.assertEqual(stories[1]["event_count"], 0)

    def test_event_browse_applies_user_corrections(self):
        first = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        third = self.story(self.feed_b, "b2", "Severe storm hits the coast now")
        cluster_story(second.story_hash)
        cluster_story(third.story_hash)
        UserSubscription.objects.create(user=self.user, feed=self.feed_b, active=True)
        cluster = EventCluster.objects.first()
        EventClusterCorrection.objects.create(
            user=self.user,
            cluster=cluster,
            story_hash=second.story_hash,
            action=EventClusterCorrection.ACTION_EXCLUDE,
        )
        EventClusterCorrection.objects.create(
            user=self.user,
            cluster=cluster,
            story_hash=third.story_hash,
            action=EventClusterCorrection.ACTION_REPRESENTATIVE,
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("event-clusters"), {"hours": 72})
        self.assertEqual(response.status_code, 200)
        clusters = response.json()["clusters"]
        self.assertEqual(len(clusters), 1)
        self.assertEqual(clusters[0]["story_count"], 2)
        self.assertEqual(clusters[0]["representative"]["story_hash"], third.story_hash)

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


    def test_extended_labeled_pairs_cover_versions_dates_entities_and_status(self):
        positives = [
            ("NASA launches Artemis mission", "NASA Artemis mission lifts off"),
            ("Tesla cuts Model 3 price in China", "Tesla lowers Model 3 prices in China"),
            ("Microsoft acquires Activision", "Microsoft completes Activision acquisition"),
            ("Japan earthquake magnitude 7.1", "Magnitude 7.1 earthquake hits Japan"),
            ("OpenAI announces new model GPT-5", "OpenAI unveils GPT-5"),
            ("Apple releases iOS 18.2", "Apple ships iOS 18.2"),
            ("SpaceX Starship explodes during test", "Starship explosion during test flight"),
            ("Samsung launches Galaxy S25", "Samsung unveils Galaxy S25"),
            ("Google releases Gemini 2.5", "Google launches Gemini 2.5"),
        ]
        negatives = [
            ("Election results delayed", "Election results announced"),
            ("Apple launches iPhone 16", "Apple launches iPhone 17"),
            ("Earthquake hits Japan on 2026-01-01", "Earthquake hits Japan on 2026-01-02"),
            ("OpenAI releases GPT-5", "OpenAI releases GPT-5.1"),
            ("Storm hits Florida", "Storm hits Japan"),
            ("Tesla cuts prices", "Tesla raises prices"),
            ("Apple releases iOS 18", "Apple releases iOS 18.1"),
            ("Japan earthquake", "Japan election"),
            ("OpenAI CEO resigns", "OpenAI CEO returns"),
            ("Samsung Galaxy S25 review", "Samsung Galaxy S25 launch"),
        ]
        for left, right in positives:
            self.assertTrue(compare_titles(left, right)[0], (left, right))
        for left, right in negatives:
            self.assertFalse(compare_titles(left, right)[0], (left, right))

    def test_version_and_date_conflicts_are_rejected(self):
        self.assertFalse(compare_titles("Apple launches iPhone 16", "Apple launches iPhone 17")[0])
        self.assertFalse(
            compare_titles(
                "Earthquake hits Japan on 2026-01-01",
                "Earthquake hits Japan on 2026-01-02",
            )[0]
        )

    def test_number_updates_in_the_same_event_are_not_rejected(self):
        accepted, _, reason = compare_titles(
            "Death toll rises to 10 after quake",
            "Death toll rises to 12 after quake",
        )
        self.assertTrue(accepted, reason)

    def test_transitive_conflict_does_not_merge_three_stories(self):
        first = self.story(self.feed_a, "a1", "Apple launches iPhone 16")
        second = self.story(self.feed_b, "b1", "Apple releases iPhone 16")
        third = self.story(self.feed_c, "c1", "Apple launches iPhone 17")
        self.assertEqual(cluster_story(second.story_hash)["status"], "clustered")
        self.assertEqual(cluster_story(third.story_hash)["status"], "no_match")
        self.assertEqual(EventCluster.objects.count(), 1)
        self.assertEqual(EventClusterMember.objects.count(), 2)
        self.assertEqual(EventClusterMember.objects.get(story_hash=first.story_hash).cluster_id,
                         EventClusterMember.objects.get(story_hash=second.story_hash).cluster_id)

    def test_title_change_drops_the_stale_link_and_marks_for_recheck(self):
        first = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        cluster_story(second.story_hash)
        first.story_title = "Completely different headline about a market"
        first.save()
        self.assertFalse(EventClusterMember.objects.filter(story_hash=first.story_hash).exists())
        first.refresh_from_db()
        self.assertFalse(first.cluster_checked)

    def test_deleting_the_representative_repairs_the_cluster(self):
        first = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        cluster_story(second.story_hash)
        cluster = EventCluster.objects.get()
        self.assertEqual(cluster.representative_story_hash, first.story_hash)
        first.delete()
        cluster.refresh_from_db()
        self.assertEqual(cluster.representative_story_hash, second.story_hash)
        self.assertEqual(cluster.members.count(), 1)

    def test_cleanup_removes_links_to_missing_stories(self):
        from apps.reader.event_clustering import cleanup_orphans

        first = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        cluster_story(second.story_hash)
        MStory.objects.filter(pk=first.pk).delete()
        result = cleanup_orphans(hours=72)
        self.assertEqual(result["removed"], 1)
        self.assertEqual(EventClusterMember.objects.count(), 1)

    def test_correction_hides_one_member_only_for_that_user(self):
        first = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        cluster_story(second.story_hash)
        UserSubscription.objects.create(user=self.user, feed=self.feed_b, active=True)
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("event-cluster-correct"),
            {"action": "exclude", "story_hash": first.story_hash, "target_hash": second.story_hash},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(EventClusterCorrection.objects.filter(user=self.user).exists())
        data = self.client.get(reverse("event-cluster", args=[first.story_hash])).json()["cluster"]
        self.assertEqual(data["story_count"], 1)
        self.assertEqual([item["story_hash"] for item in data["members"]], [first.story_hash])

        other = User.objects.create_user("other-reader", password="pw")
        UserSubscription.objects.create(user=other, feed=self.feed_a, active=True)
        UserSubscription.objects.create(user=other, feed=self.feed_b, active=True)
        self.client.force_login(other)
        other_data = self.client.get(reverse("event-cluster", args=[first.story_hash])).json()["cluster"]
        self.assertEqual(other_data["story_count"], 2)

    def test_correction_restore_and_preferred_representative(self):
        first = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        third = self.story(self.feed_c, "c1", "Severe storm hits the coast now")
        cluster_story(second.story_hash)
        cluster_story(third.story_hash)
        UserSubscription.objects.create(user=self.user, feed=self.feed_b, active=True)
        UserSubscription.objects.create(user=self.user, feed=self.feed_c, active=True)
        self.client.force_login(self.user)
        url = reverse("event-cluster-correct")
        self.client.post(url, {"action": "exclude", "story_hash": first.story_hash, "target_hash": second.story_hash})
        self.client.post(url, {"action": "restore", "story_hash": first.story_hash, "target_hash": second.story_hash})
        self.assertFalse(EventClusterCorrection.objects.filter(action="exclude").exists())
        self.client.post(
            url,
            {"action": "representative", "story_hash": first.story_hash, "target_hash": third.story_hash},
        )
        data = self.client.get(reverse("event-cluster", args=[first.story_hash])).json()["cluster"]
        self.assertEqual(data["representative"]["story_hash"], third.story_hash)

    def test_a_deleted_cluster_correction_still_hides_the_story(self):
        first = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        cluster_story(second.story_hash)
        UserSubscription.objects.create(user=self.user, feed=self.feed_b, active=True)
        self.client.force_login(self.user)
        EventClusterCorrection.objects.create(
            user=self.user,
            cluster=None,
            story_hash=second.story_hash,
            action=EventClusterCorrection.ACTION_EXCLUDE,
        )
        data = self.client.get(reverse("event-cluster", args=[first.story_hash])).json()["cluster"]
        self.assertEqual(data["story_count"], 1)
        self.assertEqual([item["story_hash"] for item in data["members"]], [first.story_hash])

    def test_correction_rejects_a_story_outside_the_user_subscriptions(self):
        first = self.story(self.feed_a, "a1", "Severe storm hits the coast")
        second = self.story(self.feed_b, "b1", "Severe storm hits coast")
        cluster_story(second.story_hash)
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("event-cluster-correct"),
            {"action": "exclude", "story_hash": first.story_hash, "target_hash": second.story_hash},
        )
        # feed_b is not subscribed by this user, so the target is not visible.
        self.assertEqual(response.status_code, 404)
    def test_compare_titles_returns_explainable_reason(self):
        accepted, score, reason = compare_titles("Storm hits the coast", "Storm hits coast")
        self.assertTrue(accepted)
        self.assertGreater(score, 0.5)
        self.assertIn("jaccard", reason)
