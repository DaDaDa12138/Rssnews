"""Load test: long AI digest vs core task latency, on the real test broker.

Run inside test_web (working tree mounted at /srv/newsblur):

    python manage.py shell < deploy/test/load_ai_vs_core.py

It seeds 50 synthetic feeds with 12 stories each, measures `task-rules` round trips
with no AI work, then starts one ai-digest-run on the dedicated ai worker (mock AI is
configured to sleep) and keeps measuring core round trips until the digest ends.
"""

import datetime
import json
import os
import statistics
import time

from django.contrib.auth.models import User
from django.utils import timezone

from apps.reader.models import AIDigest, UserSubscription
from apps.reader.tasks import TaskAIDigest, TaskRules
from apps.rss_feeds.models import Feed, MStory

FEEDS = 50
STORIES_PER_FEED = 12
BASELINE_SAMPLES = 10
MAX_WAIT = 1500
LOAD_SECONDS = int(os.environ.get("LOAD_SECONDS", "0") or 0)

started = time.time()
user, _ = User.objects.get_or_create(username="load_probe")
feed_ids = []
for index in range(FEEDS):
    feed, _ = Feed.objects.get_or_create(
        feed_address=f"https://load-{index}.example.com/feed.xml",
        defaults={
            "feed_link": f"https://load-{index}.example.com/",
            "feed_title": f"Load feed {index}",
        },
    )
    feed_ids.append(feed.pk)
    UserSubscription.objects.get_or_create(user=user, feed=feed, defaults={"active": True})
    existing = MStory.objects.filter(story_feed_id=feed.pk).count()
    for story_index in range(existing, STORIES_PER_FEED):
        MStory.objects.create(
            story_feed_id=feed.pk,
            story_guid=f"load-{index}-{story_index}",
            story_title=f"Load story {index}/{story_index}",
            story_content="<p>" + ("body text " * 60) + "</p>",
            story_date=timezone.now() - datetime.timedelta(hours=story_index),
        )

print(json.dumps({"stage": "seeded", "feeds": len(feed_ids), "seconds": round(time.time() - started, 1)}))


def roundtrip():
    begin = time.time()
    result = TaskRules.delay()
    result.get(timeout=120)
    return (time.time() - begin) * 1000


baseline = [roundtrip() for _ in range(BASELINE_SAMPLES)]

samples = []
digests = []
load_deadline = time.time() + (LOAD_SECONDS or MAX_WAIT)
while time.time() < load_deadline:
    digest = AIDigest.objects.create(
        user=user,
        window_hours=24,
        since=timezone.now() - datetime.timedelta(days=1),
        until=timezone.now(),
        feed_ids=feed_ids,
        options={"per_feed": STORIES_PER_FEED},
        status="pending",
    )
    TaskAIDigest.delay(digest.pk)
    while time.time() < load_deadline:
        digest.refresh_from_db()
        if digest.status in ("done", "error", "cancelled"):
            break
        samples.append(roundtrip())
        time.sleep(2)
    digests.append({"id": digest.pk, "status": digest.status, "error": digest.error})
    if LOAD_SECONDS:
        time.sleep(5)

digest.refresh_from_db()
report = {
    "feeds": len(feed_ids),
    "stories": len(feed_ids) * STORIES_PER_FEED,
    "baseline_ms": baseline,
    "during_ai_ms": samples,
    "baseline_p50": round(statistics.median(baseline), 1),
    "during_p50": round(statistics.median(samples), 1) if samples else None,
    "during_p95": round(sorted(samples)[int(len(samples) * 0.95) - 1], 1) if samples else None,
    "digests": digests,
    "digest_status": digest.status,
    "digest_error": digest.error,
    "digest_story_count": digest.story_count,
    "digest_seconds": round(time.time() - started, 1),
}
print(json.dumps(report, indent=2))
