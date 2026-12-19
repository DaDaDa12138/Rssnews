"""Explicit, bounded full-text preparation for a small set of stories.

Nothing here fetches a publisher page in the web request. The endpoint only
authorizes the selected stories, queues one small batch on the normal feed
worker, and exposes that job's cached state for polling. Existing cached full
text is never re-fetched by this path.
"""

import json as jsonlib
import secrets

from django.core.cache import cache

from ._base import *  # noqa: F401,F403

from apps.reader.models import UserSubscription
from apps.rss_feeds.models import MStarredStory, MStory
from apps.rss_feeds.tasks import PrepareFulltextBatch

FULLTEXT_PREPARE_MAX_ITEMS = 10
FULLTEXT_PREPARE_JOB_TTL = 1800
FULLTEXT_PREPARE_RATE_SECONDS = 5
_FULLTEXT_JOB_KEY = "fulltext_prepare_job:%s:%s"
_FULLTEXT_RUNNING_KEY = "fulltext_prepare_running:%s"
_FULLTEXT_RATE_KEY = "fulltext_prepare_rate:%s"


def _fulltext_job_key(user_id, job_id):
    return _FULLTEXT_JOB_KEY % (user_id, job_id)


def _prepare_payload(request):
    """Accept JSON or the form encoding used by NEWSBLUR.assets.make_request."""
    if request.content_type and "json" in request.content_type:
        try:
            return jsonlib.loads(request.body.decode("utf-8") or "{}")
        except (UnicodeDecodeError, ValueError):
            return None
    if request.POST:
        payload = request.POST.dict()
        for key in ("story_hashes[]", "story_hashes"):
            if key in request.POST:
                payload["story_hashes"] = request.POST.getlist(key)
                payload.pop(key, None)
        return payload
    try:
        return jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return None


@ajax_login_required
@json.json_view
def fulltext_prepare(request):
    """Queue or poll a small explicit full-text preparation batch."""
    if request.method != "POST":
        return dict(code=-1, message=gettext("Full-text preparation takes a POST."))
    payload = _prepare_payload(request)
    if not isinstance(payload, dict):
        return dict(code=-1, message=gettext("Malformed request body."))

    job_id = str(payload.get("job_id") or "").strip()
    if job_id:
        try:
            job = cache.get(_fulltext_job_key(request.user.pk, job_id))
        except Exception:
            return dict(code=-1, error_code="cache_unavailable",
                        message=gettext("Full-text preparation is temporarily unavailable."))
        if not isinstance(job, dict):
            return dict(code=-1, error_code="job_expired",
                        message=gettext("That full-text job expired."))
        return dict(code=1, job=job, job_id=job_id, state=job.get("state"))

    raw_hashes = payload.get("story_hashes")
    if not isinstance(raw_hashes, list):
        return dict(code=-1, message=gettext("Pick a few stories first."))
    story_hashes = []
    for value in raw_hashes:
        if isinstance(value, str) and value.strip():
            story_hashes.append(value.strip())
    story_hashes = list(dict.fromkeys(story_hashes))
    if not story_hashes:
        return dict(code=-1, message=gettext("Pick a few stories first."))
    if len(story_hashes) > FULLTEXT_PREPARE_MAX_ITEMS:
        return dict(code=-1, message=gettext("Pick %(max)s stories or fewer.") % {
            "max": FULLTEXT_PREPARE_MAX_ITEMS
        })

    # Authorize every story before queueing. Missing and forbidden stories get
    # the same answer so the endpoint cannot be used to enumerate hashes.
    authorized = []
    for story_hash in story_hashes:
        story, _ = MStory.find_story(story_hash=story_hash)
        if story is None:
            return dict(code=-1, message=gettext("Some stories are not available."))
        allowed = (
            UserSubscription.objects.filter(user=request.user, feed_id=story.story_feed_id, active=True).exists()
            or MStarredStory.objects.filter(user_id=request.user.pk, story_hash=story.story_hash).exists()
        )
        if not allowed:
            return dict(code=-1, message=gettext("Some stories are not available."))
        authorized.append((story.story_hash, story.story_feed_id, (story.story_title or "")[:200]))

    try:
        running = cache.get(_FULLTEXT_RUNNING_KEY % request.user.pk)
        if isinstance(running, dict) and running.get("state") in ("queued", "running"):
            running_job = cache.get(_fulltext_job_key(request.user.pk, running.get("job_id")))
            if isinstance(running_job, dict) and running_job.get("state") in ("queued", "running"):
                return dict(code=1, job=running_job, job_id=running_job.get("job_id"),
                            state=running_job.get("state"), deduplicated=True)
        if not cache.add(_FULLTEXT_RATE_KEY % request.user.pk, 1, timeout=FULLTEXT_PREPARE_RATE_SECONDS):
            return dict(code=-1, error_code="rate_limited",
                        message=gettext("Please wait a few seconds before preparing more stories."))
    except Exception:
        return dict(code=-1, error_code="cache_unavailable",
                    message=gettext("Full-text preparation is temporarily unavailable."))

    job_id = secrets.token_urlsafe(12)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    job = {
        "job_id": job_id,
        "state": "queued",
        "total": len(authorized),
        "completed": 0,
        "items": [
            {"story_hash": story_hash, "feed_id": feed_id, "title": title,
             "status": "queued", "updated_at": None}
            for story_hash, feed_id, title in authorized
        ],
        "created_at": now,
        "updated_at": now,
    }
    try:
        cache.set(_fulltext_job_key(request.user.pk, job_id), job, timeout=FULLTEXT_PREPARE_JOB_TTL)
        cache.set(_FULLTEXT_RUNNING_KEY % request.user.pk,
                  {"job_id": job_id, "state": "queued"}, timeout=FULLTEXT_PREPARE_JOB_TTL)
    except Exception:
        return dict(code=-1, error_code="cache_unavailable",
                    message=gettext("Full-text preparation is temporarily unavailable."))

    try:
        PrepareFulltextBatch.apply_async(
            args=(request.user.pk, job_id, [item[0] for item in authorized]),
            queue="update_feeds",
        )
    except Exception:
        job.update(state="failed", error_code="queue_unavailable")
        try:
            cache.set(_fulltext_job_key(request.user.pk, job_id), job, timeout=FULLTEXT_PREPARE_JOB_TTL)
            cache.delete(_FULLTEXT_RATE_KEY % request.user.pk)
            cache.delete(_FULLTEXT_RUNNING_KEY % request.user.pk)
        except Exception:
            pass
        return dict(code=-1, error_code="queue_unavailable",
                    message=gettext("Full-text preparation could not be queued."),
                    job_id=job_id, state="failed")

    return dict(code=1, job=job, job_id=job_id, state="queued")
