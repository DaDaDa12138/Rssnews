"""R49: effective-cache reconciliation and server-enforced retry policy."""

import datetime
import json
import zlib
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.reader.models import UserSubscription
import importlib

fp = importlib.import_module("apps.reader.views.fulltext_prepare")
from apps.rss_feeds import fulltext_retry
from apps.rss_feeds.models import Feed, MStory

LOCO = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
REAL = '<p>' + ('A real article paragraph with enough prose. ' * 20) + '</p>'


@override_settings(CACHES=LOCO)
class FulltextCacheReconcileR49Tests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user('r49-reconcile', 'r49r@example.com', 'x')
        self.feed = Feed.objects.create(feed_title='R49 reconcile', feed_address='http://r49-reconcile.example.invalid/feed')
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)

    def make_story(self, index, text_z):
        return MStory.objects.create(
            story_hash='%s:%06d' % (self.feed.pk, index),
            story_guid='r49-reconcile-%s' % index,
            story_feed_id=self.feed.pk,
            story_title='R49 reconcile %s' % index,
            story_content='<p>RSS body.</p>',
            story_date=timezone.now(),
            original_text_z=text_z,
            original_text_meta={'status': 'saved', 'reason': 'saved'},
        )

    def test_saved_cache_becomes_existing_fulltext_with_revision(self):
        story = self.make_story(1, zlib.compress(REAL.encode('utf-8')))
        job = {'items': [{'story_hash': story.story_hash, 'status': 'no_fulltext',
                          'reason': 'quality_not_better'}]}
        fp._reconcile_job_items(job)
        item = job['items'][0]
        self.assertEqual(item['status'], 'existing_fulltext')
        self.assertEqual(item['reason'], 'already_cached')
        self.assertEqual(item['reconciled'], 'cache_present')
        self.assertEqual(item['retry_class'], fulltext_retry.SAVED)
        self.assertTrue(item['cache_valid'])
        self.assertTrue(item['cache_revision'])
        self.assertEqual(item['original_status'], 'no_fulltext')

    def test_corrupt_saved_cache_is_not_claimed_as_saved(self):
        story = self.make_story(2, b'not-zlib')
        job = {'items': [{'story_hash': story.story_hash, 'status': 'saved',
                          'reason': 'saved', 'meta_status': 'saved'}]}
        fp._reconcile_job_items(job)
        item = job['items'][0]
        self.assertEqual(item['status'], 'no_fulltext')
        self.assertEqual(item['reason'], 'cache_unreadable')
        self.assertEqual(item['reconciled'], 'cache_missing')
        self.assertEqual(item['attempt_status'], 'saved')
        self.assertEqual(item['retry_class'], fulltext_retry.RETRYABLE)
        self.assertFalse(item['cache_valid'])

    def test_missing_row_does_not_keep_saved_status(self):
        job = {'items': [{'story_hash': '999:missing', 'status': 'saved', 'reason': 'saved'}]}
        fp._reconcile_job_items(job)
        item = job['items'][0]
        self.assertEqual(item['status'], 'no_fulltext')
        self.assertEqual(item['reason'], 'cache_missing')
        self.assertEqual(item['retry_class'], fulltext_retry.RETRYABLE)


@override_settings(CACHES=LOCO)
class FulltextRetryEndpointR49Tests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user('r49-retry', 'r49t@example.com', 'x')
        self.feed = Feed.objects.create(feed_title='R49 retry', feed_address='http://r49-retry.example.invalid/feed')
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        self.story_ok = MStory.objects.create(
            story_hash='%s:%06d' % (self.feed.pk, 1), story_guid='r49-retry-1',
            story_feed_id=self.feed.pk, story_title='R49 retry 1', story_content='<p>RSS.</p>',
            story_date=timezone.now(),
        )
        self.story_perm = MStory.objects.create(
            story_hash='%s:%06d' % (self.feed.pk, 2), story_guid='r49-retry-2',
            story_feed_id=self.feed.pk, story_title='R49 retry 2', story_content='<p>RSS.</p>',
            story_date=timezone.now(),
        )
        self.client.defaults['HTTP_USER_AGENT'] = UA
        self.client.force_login(self.user)

    def put_job(self, job_id, items, retry_depth=0):
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        cache.set('fulltext_prepare_job:%s:%s' % (self.user.pk, job_id), {
            'job_id': job_id, 'state': 'done', 'total': len(items), 'completed': len(items),
            'items': items, 'created_at': now, 'updated_at': now, 'retry_depth': retry_depth,
        }, 600)

    def post(self, payload):
        return json.loads(self.client.post(
            reverse('fulltext-prepare'), data=json.dumps(payload),
            content_type='application/json', HTTP_USER_AGENT=UA,
        ).content)

    def retryable_item(self, story):
        return {'story_hash': story.story_hash, 'status': 'no_fulltext', 'reason': 'http_error',
                'retry_class': fulltext_retry.RETRYABLE}

    def permanent_item(self, story):
        return {'story_hash': story.story_hash, 'status': 'no_fulltext', 'reason': 'quality_not_better',
                'retry_class': fulltext_retry.PERMANENT}

    def test_retry_accepts_retryable_and_records_attempt(self):
        self.put_job('r49-prev-1', [self.retryable_item(self.story_ok)])
        with patch('apps.reader.views.fulltext_prepare.PrepareFulltextBatch.apply_async') as queue:
            response = self.post({'story_hashes': [self.story_ok.story_hash], 'retry_of': 'r49-prev-1'})
        self.assertEqual(response['code'], 1, response)
        self.assertEqual(response['job']['retry_of'], 'r49-prev-1')
        self.assertEqual(response['job']['retry_depth'], 1)
        self.assertEqual(queue.call_count, 1)

    def test_retry_rejects_permanent_item_before_queue(self):
        self.put_job('r49-prev-2', [self.permanent_item(self.story_perm)])
        with patch('apps.reader.views.fulltext_prepare.PrepareFulltextBatch.apply_async') as queue:
            response = self.post({'story_hashes': [self.story_perm.story_hash], 'retry_of': 'r49-prev-2'})
        self.assertEqual(response['code'], -1)
        self.assertEqual(response['error_code'], 'not_retryable')
        self.assertEqual(queue.call_count, 0)

    def test_retry_limit_and_cooldown(self):
        self.put_job('r49-prev-3', [self.retryable_item(self.story_ok)], retry_depth=2)
        with patch('apps.reader.views.fulltext_prepare.PrepareFulltextBatch.apply_async'):
            limited = self.post({'story_hashes': [self.story_ok.story_hash], 'retry_of': 'r49-prev-3'})
        self.assertEqual(limited['error_code'], 'retry_limit')
        self.put_job('r49-prev-4', [self.retryable_item(self.story_ok)])
        with patch('apps.reader.views.fulltext_prepare.PrepareFulltextBatch.apply_async'):
            first = self.post({'story_hashes': [self.story_ok.story_hash], 'retry_of': 'r49-prev-4'})
        self.assertEqual(first['code'], 1, first)
        cache.delete('fulltext_prepare_running:%s' % self.user.pk)
        with patch('apps.reader.views.fulltext_prepare.PrepareFulltextBatch.apply_async'):
            second = self.post({'story_hashes': [self.story_ok.story_hash], 'retry_of': 'r49-prev-4'})
        self.assertEqual(second['error_code'], 'retry_cooldown')

    def test_unknown_retry_job_is_expired(self):
        response = self.post({'story_hashes': [self.story_ok.story_hash], 'retry_of': 'missing-job'})
        self.assertEqual(response['error_code'], 'job_expired')
