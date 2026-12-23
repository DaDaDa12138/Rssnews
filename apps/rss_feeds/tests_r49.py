"""R49: effective full-text cache, CAS cleanup and retry classification."""

import base64
import hashlib
import threading
import zlib
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from django.core.management import call_command
from django.db import connections
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.utils import timezone

from apps.rss_feeds import fulltext_cache, fulltext_retry
from apps.rss_feeds.models import Feed, MStory

TELEGRAM_SHELL = (
    '<html><body><p>Download for Mac\nContext\nEmbed\nView In Channel\n'
    '&lt;script async src="https://telegram.org/js/telegram-widget.js?24" '
    'data-telegram-post="linux_do_channel/550804" data-width="100%"&gt;&lt;/script&gt;\nCopy</p></body></html>'
)
REAL_ARTICLE = '<p>' + ('A real article paragraph with enough prose. ' * 20) + '</p>'


class FulltextCacheR49Tests(SimpleTestCase):
    def test_valid_cache_has_revision_and_chars(self):
        text = '<p>Saved article body.</p>'
        state = fulltext_cache.state(zlib.compress(text.encode('utf-8')), {}, verify=True)
        self.assertTrue(state['available'])
        self.assertTrue(state['valid'])
        self.assertEqual(state['chars'], len(text))
        self.assertEqual(state['cache_revision'], hashlib.sha256(text.encode('utf-8')).hexdigest())

    def test_corrupt_and_empty_are_not_effective_cache(self):
        corrupt = fulltext_cache.state(b'not-zlib', {}, verify=True)
        self.assertFalse(corrupt['available'])
        self.assertEqual(corrupt['reason'], 'cache_unreadable')
        empty = fulltext_cache.state(zlib.compress(b'   '), {}, verify=True)
        self.assertFalse(empty['available'])
        self.assertEqual(empty['reason'], 'cache_empty')

    def test_metadata_only_respects_recorded_invalidity(self):
        state = fulltext_cache.state(b'x', {'cache_valid': False, 'reason': 'cache_invalid'}, verify=False)
        self.assertFalse(state['available'])
        self.assertFalse(state['valid'])

    def test_retry_class_is_stable_for_saved_permanent_and_transient(self):
        self.assertEqual(fulltext_retry.classify('saved', None), fulltext_retry.SAVED)
        self.assertEqual(fulltext_retry.classify('existing_fulltext', 'already_cached'), fulltext_retry.SAVED)
        self.assertEqual(fulltext_retry.classify('no_fulltext', 'quality_not_better'), fulltext_retry.PERMANENT)
        self.assertEqual(fulltext_retry.classify('no_fulltext', 'http_error'), fulltext_retry.RETRYABLE)
        self.assertEqual(fulltext_retry.classify('blocked', 'route_unavailable'), fulltext_retry.PERMANENT)
        self.assertEqual(fulltext_retry.classify('blocked', 'cache_missing'), fulltext_retry.RETRYABLE)


class CleanupCasR49Tests(TestCase):
    def setUp(self):
        self.feed = Feed.objects.create(feed_title='R49 cleanup', feed_address='http://r49-cleanup.example.invalid/feed')
        self.story = MStory.objects.create(
            story_hash='%s:%06d' % (self.feed.pk, 1),
            story_guid='r49-cleanup-1',
            story_feed_id=self.feed.pk,
            story_title='R49 cleanup story',
            story_content='<p>RSS body remains intact.</p>',
            story_date=timezone.now(),
            original_text_z=zlib.compress(TELEGRAM_SHELL.encode('utf-8')),
            original_text_meta={'status': 'saved', 'reason': 'saved', 'cache_revision': 'old'},
        )

    def run_cleanup(self, *args):
        out = StringIO()
        call_command('clean_embedded_fulltext', *args, stdout=out)
        return out.getvalue()

    def test_apply_removes_shell_and_restore_roundtrips(self):
        before = fulltext_cache.as_bytes(self.story.original_text_z)
        self.run_cleanup('--apply', '--hash', self.story.story_hash)
        self.story.refresh_from_db()
        self.assertIsNone(self.story.original_text_z)
        meta = self.story.original_text_meta
        self.assertEqual(meta['reason'], 'embedded_shell')
        self.assertEqual(meta['cleanup_generation'], 1)
        self.assertEqual(base64.b64decode(meta['removed_fulltext_z_b64']), before)
        self.assertEqual(meta['removed_previous_meta']['reason'], 'saved')

        self.run_cleanup('--restore', '--hash', self.story.story_hash)
        self.story.refresh_from_db()
        self.assertEqual(fulltext_cache.as_bytes(self.story.original_text_z), before)
        restored = self.story.original_text_meta
        self.assertEqual(restored['reason'], 'saved')
        self.assertTrue(restored.get('cache_valid'))
        self.assertEqual(restored['cache_revision'], hashlib.sha256(TELEGRAM_SHELL.encode('utf-8')).hexdigest())

    def test_apply_skips_when_locked_row_changed_after_scan(self):
        changed = zlib.compress(REAL_ARTICLE.encode('utf-8'))
        fake = SimpleNamespace(
            pk=self.story.pk,
            story_hash=self.story.story_hash,
            original_text_z=changed,
            original_text_meta={'status': 'saved', 'reason': 'saved'},
            save=lambda **kwargs: (_ for _ in ()).throw(AssertionError('must not save changed row')),
        )
        with patch.object(MStory.objects, 'select_for_update') as lock:
            lock.return_value.only.return_value.get.return_value = fake
            output = self.run_cleanup('--apply', '--hash', self.story.story_hash)
        self.assertIn("'skipped_changed': 1", output)
        self.story.refresh_from_db()
        self.assertEqual(fulltext_cache.as_bytes(self.story.original_text_z), zlib.compress(TELEGRAM_SHELL.encode('utf-8')))
        self.assertEqual(self.story.original_text_meta.get('reason'), 'saved')

    def test_restore_rejects_tampered_archive(self):
        self.run_cleanup('--apply', '--hash', self.story.story_hash)
        self.story.refresh_from_db()
        meta = dict(self.story.original_text_meta)
        meta['removed_shell_sha256'] = '0' * 64
        self.story.original_text_meta = meta
        self.story.save(update_fields=['original_text_meta'])
        self.run_cleanup('--restore', '--hash', self.story.story_hash)
        self.story.refresh_from_db()
        self.assertIsNone(self.story.original_text_z)
        self.assertEqual(self.story.original_text_meta['reason'], 'embedded_shell')


class MutationReadbackR49Tests(TestCase):
    def setUp(self):
        self.feed = Feed.objects.create(feed_title='R49 readback', feed_address='http://r49-readback.example.invalid/feed')
        self.story = MStory.objects.create(
            story_hash='%s:%06d' % (self.feed.pk, 1), story_guid='r49-readback-1',
            story_feed_id=self.feed.pk, story_title='R49 readback story',
            story_content='<p>Readback body.</p>', story_date=timezone.now(),
        )
        self.other = MStory.objects.create(
            story_hash='%s:%06d' % (self.feed.pk, 2), story_guid='r49-readback-2',
            story_feed_id=self.feed.pk, story_title='R49 readback story 2',
            story_content='<p>Readback body 2.</p>', story_date=timezone.now(),
        )

    def test_readback_uses_actual_mutation_set_and_reports_missing(self):
        from utils.feed_fetcher import ProcessFeed
        process = ProcessFeed(self.feed.pk, {}, {})
        process.refresh_feed()
        result = process._readback_story_hashes(
            [self.story.story_hash, self.other.story_hash],
            {'new_story_hashes': [self.story.story_hash],
             'updated_story_hashes': [self.other.story_hash]},
        )
        self.assertEqual(result['mode'], 'mutations')
        self.assertEqual(result['expected'], 2)
        self.assertEqual(result['actual'], 2)
        self.assertEqual(result['found'], 2)
        self.assertEqual(result['missing'], [])
        self.assertTrue(result['content_sha256'])
        self.assertFalse(result['truncated'])

        missing = process._readback_story_hashes(
            [self.story.story_hash],
            {'new_story_hashes': [self.story.story_hash, '999:missing']},
        )
        self.assertEqual(missing['expected'], 2)
        self.assertEqual(missing['actual'], 1)
        self.assertEqual(len(missing['missing']), 1)

    def test_projection_detects_title_or_content_mismatch(self):
        from apps.rss_feeds import story_projection
        from utils.feed_fetcher import ProcessFeed
        process = ProcessFeed(self.feed.pk, {}, {})
        process.refresh_feed()
        projection = story_projection.entry_from_story(self.story)
        result = process._readback_story_hashes(
            [self.story.story_hash],
            {'new_story_hashes': [self.story.story_hash],
             'mutation_projections': [projection]},
        )
        self.assertEqual(result['mode'], 'mutations')
        self.assertEqual(result['actual'], 1)
        self.assertEqual(result['mismatch'], [])
        self.assertEqual(result['expected_digest'], result['actual_digest'])
        self.assertTrue(result['items'][0]['match'])

        MStory.objects.filter(pk=self.story.pk).update(story_title='A different title')
        mismatch = process._readback_story_hashes(
            [self.story.story_hash],
            {'new_story_hashes': [self.story.story_hash],
             'mutation_projections': [projection]},
        )
        self.assertEqual(mismatch['actual'], 0)
        self.assertEqual(len(mismatch['mismatch']), 1)
        self.assertNotEqual(mismatch['expected_digest'], mismatch['actual_digest'])
        self.assertFalse(mismatch['items'][0]['match'])

    def test_empty_story_content_readback_matches_projection(self):
        from apps.rss_feeds import story_projection
        from utils.feed_fetcher import ProcessFeed
        empty = MStory.objects.create(
            story_hash='%s:%06d' % (self.feed.pk, 3), story_guid='r49-readback-empty',
            story_feed_id=self.feed.pk, story_title='R49 empty body story',
            story_content='', story_date=timezone.now(),
        )
        self.assertFalse(empty.story_content_z)
        process = ProcessFeed(self.feed.pk, {}, {})
        process.refresh_feed()
        projection = story_projection.entry_from_story(empty)
        result = process._readback_story_hashes(
            [empty.story_hash],
            {'new_story_hashes': [empty.story_hash],
             'mutation_projections': [projection]},
        )
        self.assertEqual(result['expected'], 1)
        self.assertEqual(result['actual'], 1)
        self.assertEqual(result['type_error'], 0)
        self.assertEqual(result['mismatch'], [])
        self.assertEqual(result['expected_digest'], result['actual_digest'])


class R49ReadbackTruthTests(TestCase):
    """R49: a readback is ok only when expected, actual and found all agree."""

    def setUp(self):
        import importlib
        self.telemetry = importlib.import_module("apps.rss_feeds.parser_telemetry")

    def record(self, feed_id, readback, runtime):
        self.telemetry.record_ingest_attempt(feed_id, {
            "mode": "rust_first", "used": "rust_first", "source": "scheduled",
            "refresh_source": "scheduled", "entries": 2, "new": 1,
            "format": "rss2", "runtime_commit": runtime, "binary_sha256": "f" * 64,
            "db_readback": readback,
        }, True, diag_stored=True)

    def test_expected_actual_mismatch_is_not_ok(self):
        import uuid
        runtime = uuid.uuid4().hex[:12]
        self.record(540, {
            "checked": 2, "found": 1, "expected": 2, "actual": 1,
            "missing": ["2:missing"], "content_sha256": "abc",
        }, runtime)
        data = self.telemetry.summarize_v3(hours=1, runtime=runtime)
        self.assertEqual(data["readback"]["ok"], 0)
        self.assertEqual(data["readback"]["fail"], 1)
        self.assertEqual(data["readback"]["expected"], 2)
        self.assertEqual(data["readback"]["actual"], 1)

    def test_truncated_mutation_readback_is_not_ok(self):
        import uuid
        runtime = uuid.uuid4().hex[:12]
        self.record(541, {
            "checked": 2, "found": 2, "expected": 2, "actual": 2,
            "truncated": True, "content_sha256": "abc",
        }, runtime)
        data = self.telemetry.summarize_v3(hours=1, runtime=runtime)
        self.assertEqual(data["readback"]["ok"], 0)
        self.assertEqual(data["readback"]["fail"], 1)


class CleanupConcurrencyR49Tests(TransactionTestCase):
    """Real PostgreSQL transactions: a refresh between scan and lock must win."""

    def setUp(self):
        self.feed = Feed.objects.create(
            feed_title='R49 cleanup concurrency',
            feed_address='http://r49-cleanup-concurrency.example.invalid/feed',
        )
        self.story = MStory.objects.create(
            story_hash='%s:%06d' % (self.feed.pk, 1),
            story_guid='r49-cleanup-concurrency-1',
            story_feed_id=self.feed.pk,
            story_title='R49 cleanup concurrency story',
            story_content='<p>RSS body remains intact.</p>',
            story_date=timezone.now(),
            original_text_z=zlib.compress(TELEGRAM_SHELL.encode('utf-8')),
            original_text_meta={'status': 'saved', 'reason': 'saved'},
        )

    def run_in_thread(self, target):
        errors = []

        def wrapped():
            try:
                target()
            except Exception as exc:  # pragma: no cover - surfaced below
                errors.append(exc)
            finally:
                connections.close_all()

        thread = threading.Thread(target=wrapped, daemon=True)
        thread.start()
        return thread, errors

    def test_apply_skips_a_refresh_that_wins_between_scan_and_lock(self):
        from apps.rss_feeds.management.commands import clean_embedded_fulltext as command_module

        scanned = threading.Event()
        proceed = threading.Event()
        original = command_module.is_embedded_shell_text

        def slow_shell_check(text):
            if not scanned.is_set():
                scanned.set()
                if not proceed.wait(15):
                    raise AssertionError('timed out waiting for refresh')
            return original(text)

        def cleanup():
            with patch.object(command_module, 'is_embedded_shell_text', side_effect=slow_shell_check):
                call_command('clean_embedded_fulltext', '--apply', '--hash', self.story.story_hash)

        thread, errors = self.run_in_thread(cleanup)
        self.assertTrue(scanned.wait(15), 'cleanup did not reach the scan')
        MStory.objects.filter(pk=self.story.pk).update(
            original_text_z=zlib.compress(REAL_ARTICLE.encode('utf-8')),
            original_text_meta={'status': 'saved', 'reason': 'saved', 'cache_valid': True},
        )
        proceed.set()
        thread.join(20)
        self.assertFalse(thread.is_alive(), 'cleanup thread did not finish')
        self.assertEqual(errors, [])
        self.story.refresh_from_db()
        self.assertEqual(
            fulltext_cache.decode_text(self.story.original_text_z), REAL_ARTICLE
        )
        self.assertEqual(self.story.original_text_meta.get('reason'), 'saved')

    def test_restore_skips_a_refresh_that_wins_between_archive_check_and_lock(self):
        call_command('clean_embedded_fulltext', '--apply', '--hash', self.story.story_hash)
        self.story.refresh_from_db()
        checked = threading.Event()
        proceed = threading.Event()
        original = fulltext_cache.decode_text

        def slow_archive_decode(value):
            if not checked.is_set():
                checked.set()
                if not proceed.wait(15):
                    raise AssertionError('timed out waiting for refresh')
            return original(value)

        def restore():
            with patch.object(fulltext_cache, 'decode_text', side_effect=slow_archive_decode):
                call_command('clean_embedded_fulltext', '--restore', '--hash', self.story.story_hash)

        thread, errors = self.run_in_thread(restore)
        self.assertTrue(checked.wait(15), 'restore did not reach the archive check')
        new_text = '<p>Fresh article after cleanup.</p>'
        MStory.objects.filter(pk=self.story.pk).update(
            original_text_z=zlib.compress(new_text.encode('utf-8')),
            original_text_meta={'status': 'saved', 'reason': 'saved', 'cache_valid': True},
        )
        proceed.set()
        thread.join(20)
        self.assertFalse(thread.is_alive(), 'restore thread did not finish')
        self.assertEqual(errors, [])
        self.story.refresh_from_db()
        self.assertEqual(fulltext_cache.decode_text(self.story.original_text_z), new_text)
        self.assertEqual(self.story.original_text_meta.get('reason'), 'saved')


class MutationProjectionIntegrationR49Tests(TestCase):
    def test_add_update_stories_records_actual_projection(self):
        from apps.rss_feeds import story_projection
        from utils.feed_fetcher import ProcessFeed
        feed = Feed.objects.create(feed_title='Projection', feed_address='http://projection.invalid/feed')
        story = {
            'guid': 'projection-guid-1',
            'title': 'Projection title',
            'link': 'https://example.com/projection',
            'published': timezone.now(),
            'author': 'Author',
            'story_content': '<p>Projection body</p>',
        }
        ret = feed.add_update_stories([story], {})
        self.assertEqual(ret['new'], 1)
        self.assertEqual(len(ret['mutation_projections']), 1)
        projection = ret['mutation_projections'][0]
        self.assertEqual(projection['payload']['story_title'], 'Projection title')
        self.assertTrue(projection['digest'])
        process = ProcessFeed(feed.pk, {}, {})
        process.refresh_feed()
        readback = process._readback_story_hashes(
            ret['new_story_hashes'],
            {'new_story_hashes': ret['new_story_hashes'],
             'mutation_projections': ret['mutation_projections']},
        )
        self.assertEqual(readback['mode'], 'mutations')
        self.assertEqual(readback['expected'], 1)
        self.assertEqual(readback['actual'], 1)
        self.assertEqual(readback['mismatch'], [])
        self.assertEqual(readback['expected_digest'], readback['actual_digest'])
