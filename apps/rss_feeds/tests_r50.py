"""R50: verified cache truth, retry classes and health metadata."""

import hashlib
import json
import zlib
from types import SimpleNamespace
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.rss_feeds import fulltext_cache, fulltext_retry
from apps.rss_feeds.models import Feed, MStory
from apps.rss_feeds.text_importer import http_failure_reason


class FulltextCacheR50Tests(SimpleTestCase):
    def test_metadata_only_never_claims_verified(self):
        blob = zlib.compress(b'<p>Legacy saved body.</p>')
        state = fulltext_cache.state(blob, {}, verify=False)
        self.assertTrue(state['available'])
        self.assertIsNone(state['valid'])
        self.assertEqual(state['verification'], 'unverified_legacy')

        digest = hashlib.sha256(b'<p>Legacy saved body.</p>').hexdigest()
        recorded = fulltext_cache.state(blob, {'cache_revision': digest}, verify=False)
        self.assertTrue(recorded['available'])
        self.assertTrue(recorded['valid'])
        self.assertEqual(recorded['verification'], 'metadata_only')

    def test_verify_compares_actual_digest_with_recorded_digest(self):
        text = '<p>Verified body.</p>'
        blob = zlib.compress(text.encode('utf-8'))
        digest = hashlib.sha256(text.encode('utf-8')).hexdigest()
        good = fulltext_cache.state(blob, {'cache_revision': digest}, verify=True)
        self.assertTrue(good['available'])
        self.assertTrue(good['valid'])
        self.assertEqual(good['verification'], 'verified')
        self.assertEqual(good['expected_sha256'], digest)
        self.assertEqual(good['content_sha256'], digest)

        bad = fulltext_cache.state(blob, {'cache_revision': '0' * 64}, verify=True)
        self.assertFalse(bad['available'])
        self.assertFalse(bad['valid'])
        self.assertEqual(bad['verification'], 'invalid')
        self.assertEqual(bad['reason'], 'cache_digest_mismatch')
        self.assertEqual(bad['expected_sha256'], '0' * 64)
        self.assertEqual(bad['content_sha256'], digest)

    def test_authoritative_invalidity_wins_even_with_bytes(self):
        blob = zlib.compress(b'<p>Old body.</p>')
        for verify in (False, True):
            state = fulltext_cache.state(
                blob, {'cache_valid': False, 'cache_reason': 'cache_digest_mismatch'},
                verify=verify,
            )
            self.assertFalse(state['available'])
            self.assertFalse(state['valid'])
            self.assertEqual(state['verification'], 'invalid')
            self.assertEqual(state['reason'], 'cache_digest_mismatch')

    def test_truncated_or_trailing_blob_is_invalid(self):
        blob = zlib.compress(b'<p>Complete body.</p>')
        truncated = fulltext_cache.state(blob[:-2], {}, verify=True)
        self.assertFalse(truncated['available'])
        self.assertEqual(truncated['reason'], 'cache_unreadable')
        trailing = fulltext_cache.state(blob + b'junk', {}, verify=True)
        self.assertFalse(trailing['available'])
        self.assertEqual(trailing['reason'], 'cache_unreadable')

    def test_decompression_is_bounded(self):
        blob = zlib.compress(b'x' * 500)
        with patch.object(fulltext_cache, 'MAX_UNCOMPRESSED_BYTES', 100):
            state = fulltext_cache.state(blob, {}, verify=True)
        self.assertFalse(state['available'])
        self.assertEqual(state['reason'], 'cache_too_large')

    def test_with_verified_meta_records_digest_and_clears_invalidity(self):
        blob = zlib.compress(b'<p>Upgrade me.</p>')
        state = fulltext_cache.state(blob, {}, verify=True)
        upgraded = fulltext_cache.with_verified_meta(
            {'status': 'saved', 'cache_valid': False, 'cache_reason': 'cache_invalid'},
            state, verified_at='2026-12-23T00:00:00+00:00',
        )
        self.assertTrue(upgraded['cache_valid'])
        self.assertEqual(upgraded['cache_reason'], '')
        self.assertEqual(upgraded['cache_revision'], state['content_sha256'])
        self.assertEqual(upgraded['verified_at'], '2026-12-23T00:00:00+00:00')


class RetryClassR50Tests(SimpleTestCase):
    def test_classes_keep_rss_no_better_and_unknown_distinct(self):
        self.assertEqual(fulltext_retry.classify('no_fulltext', 'quality_not_better'), fulltext_retry.NO_BETTER)
        self.assertEqual(fulltext_retry.classify('no_fulltext', 'rss_better'), fulltext_retry.NO_BETTER)
        self.assertEqual(fulltext_retry.classify('no_fulltext', 'some_new_reason'), fulltext_retry.UNKNOWN)
        self.assertEqual(fulltext_retry.classify('no_fulltext', 'http_permanent'), fulltext_retry.PERMANENT)
        self.assertEqual(fulltext_retry.classify('no_fulltext', 'blocked'), fulltext_retry.PERMANENT)
        self.assertEqual(fulltext_retry.classify('no_fulltext', 'network_error'), fulltext_retry.RETRYABLE)
        self.assertEqual(fulltext_retry.classify('no_fulltext', 'cache_digest_mismatch'), fulltext_retry.RETRYABLE)

    def test_http_failure_classifier_separates_transient_and_refusal(self):
        def response(status, content=b''):
            return SimpleNamespace(status_code=status, content=content, url='http://example.invalid/a')

        self.assertEqual(http_failure_reason(None), 'http_error')
        self.assertEqual(http_failure_reason(response(429)), 'http_error')
        self.assertEqual(http_failure_reason(response(503)), 'http_error')
        self.assertEqual(http_failure_reason(response(500)), 'http_error')
        self.assertEqual(http_failure_reason(response(404)), 'http_permanent')
        self.assertEqual(http_failure_reason(response(403)), 'blocked')
        self.assertIsNone(http_failure_reason(response(200)))


class HealthCacheSampleR50Tests(TestCase):
    def test_latest_story_sample_reports_legacy_cache_without_verifying(self):
        from apps.reader.views.health import _latest_stories

        feed = Feed.objects.create(
            feed_title='R50 health', feed_address='http://r50-health.example.invalid/feed'
        )
        story = MStory.objects.create(
            story_hash='%s:%06d' % (feed.pk, 1),
            story_guid='r50-health-1',
            story_feed_id=feed.pk,
            story_title='R50 health story',
            story_content='<p>RSS body.</p>',
            story_date=timezone.now(),
            original_text_z=zlib.compress(b'<p>Legacy saved body.</p>'),
            original_text_meta={'status': 'saved', 'reason': 'saved'},
        )
        sample = _latest_stories([feed.pk])[feed.pk][2]
        cached = sample['cached_fulltext']
        self.assertTrue(cached['available'])
        self.assertEqual(cached['verification'], 'unverified_legacy')
        self.assertEqual(sample['content_source'], 'saved_fulltext')
        self.assertEqual(story.story_hash, sample['story_hash'])


class OriginalTextCacheApiR50Tests(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        from apps.reader.models import UserSubscription

        self.user = User.objects.create_user('r50-cache', 'r50c@example.com', 'x')
        self.feed = Feed.objects.create(
            feed_title='R50 cache API', feed_address='http://r50-cache.example.invalid/feed'
        )
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        self.client.force_login(self.user)

    def test_cached_only_verifies_legacy_blob_and_upgrades_metadata(self):
        from django.urls import reverse

        text = '<p>%s</p>' % ('A legacy readable paragraph. ' * 10)
        story = MStory.objects.create(
            story_hash='%s:%06d' % (self.feed.pk, 1), story_guid='r50-cache-1',
            story_feed_id=self.feed.pk, story_title='Legacy cache', story_content='<p>RSS.</p>',
            story_date=timezone.now(), original_text_z=zlib.compress(text.encode('utf-8')),
            original_text_meta={'status': 'saved', 'reason': 'saved'},
        )
        response = self.client.get(
            reverse('original-text'), {'story_hash': story.story_hash, 'cached_only': 1},
            HTTP_USER_AGENT='Mozilla/5.0',
        )
        payload = json.loads(response.content)
        self.assertTrue(payload['original_text'])
        self.assertFalse(payload['failed'])
        self.assertEqual(payload['cache_verification'], 'verified')
        story.refresh_from_db()
        self.assertTrue(story.original_text_meta.get('cache_valid'))
        self.assertEqual(
            story.original_text_meta.get('cache_revision'),
            hashlib.sha256(text.encode('utf-8')).hexdigest(),
        )

    def test_cached_only_never_returns_corrupt_blob(self):
        from django.urls import reverse

        story = MStory.objects.create(
            story_hash='%s:%06d' % (self.feed.pk, 2), story_guid='r50-cache-2',
            story_feed_id=self.feed.pk, story_title='Corrupt cache', story_content='<p>RSS.</p>',
            story_date=timezone.now(), original_text_z=b'not-zlib',
            original_text_meta={'status': 'saved', 'reason': 'saved'},
        )
        response = self.client.get(
            reverse('original-text'), {'story_hash': story.story_hash, 'cached_only': 1},
            HTTP_USER_AGENT='Mozilla/5.0',
        )
        payload = json.loads(response.content)
        self.assertTrue(payload['failed'])
        self.assertIsNone(payload['original_text'])
        self.assertEqual(payload['reason'], 'cache_unreadable')
        self.assertFalse(payload['cache_valid'])

class TelemetryReadbackR50Tests(TestCase):
    def setUp(self):
        from apps.rss_feeds import parser_telemetry
        self.telemetry = parser_telemetry
        self.client = cache.client.get_client()
        for key in self.client.scan_iter(match="rss_feeds:parser_telemetry:v3:*"):
            self.client.delete(key)

    def test_unchanged_readback_is_not_a_verified_mutation(self):
        telemetry = self.telemetry
        telemetry.record_ingest_attempt(540, {
            "mode": "rust_first", "used": "rust_first", "source": "refresh",
            "refresh_source": "scheduled", "entries": 2, "new": 0, "updated": 0,
            "format": "rss2", "runtime_commit": "abcdef012345", "binary_sha256": "f" * 64,
            "db_readback": {
                "mode": "sample", "checked": 2, "found": 2, "expected": 2,
                "actual": 2, "content_sha256": "abc",
            },
        }, True, diag_stored=True)
        data = telemetry.summarize_v3(hours=1)
        self.assertEqual(data["readback"]["unchanged_checked"], 1)
        self.assertEqual(data["readback"]["verified_mutations"], 0)
        self.assertEqual(data["readback"]["expected"], 0)
        self.assertEqual(data["readback"]["expected_unchanged"], 2)

    def test_mutation_readback_is_counted_as_verified_mutations(self):
        telemetry = self.telemetry
        telemetry.record_ingest_attempt(541, {
            "mode": "rust_first", "used": "rust_first", "source": "refresh",
            "refresh_source": "scheduled", "entries": 2, "new": 2,
            "format": "rss2", "runtime_commit": "abcdef012345", "binary_sha256": "f" * 64,
            "db_readback": {
                "mode": "mutations", "checked": 2, "found": 2, "expected": 2,
                "actual": 2, "content_sha256": "abc", "expected_digest": "abc",
            },
        }, True, diag_stored=True)
        data = telemetry.summarize_v3(hours=1)
        self.assertEqual(data["readback"]["verified_mutations"], 1)
        self.assertEqual(data["readback"]["unchanged_checked"], 0)
        self.assertEqual(data["readback"]["expected"], 2)
