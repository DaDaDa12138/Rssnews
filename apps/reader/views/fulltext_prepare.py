"""Explicit, bounded full-text preparation for a small set of stories.

Nothing here fetches a publisher page in the web request. The endpoint only
authorizes the selected stories, queues one small batch on the normal feed
worker, and exposes that job's cached state for polling. Existing cached full
text is never re-fetched by this path.
"""

import datetime
import hashlib
import json as jsonlib
import secrets

from django.core.cache import cache

from ._base import *  # noqa: F401,F403

from apps.reader.models import UserSubscription
from apps.rss_feeds import fulltext_cache, fulltext_retry
from apps.rss_feeds.models import Feed, MStarredStory, MStory
from apps.rss_feeds.tasks import PrepareFulltextBatch

FULLTEXT_PREPARE_MAX_ITEMS = 10
FULLTEXT_PREPARE_JOB_TTL = 1800
FULLTEXT_PREPARE_RATE_SECONDS = 5
FULLTEXT_PREPARE_STALE_SECONDS = 300
FULLTEXT_PREPARE_RETRY_SECONDS = 10
FULLTEXT_PREPARE_MAX_RETRIES = 2
_FULLTEXT_JOB_KEY = "fulltext_prepare_job:%s:%s"
_FULLTEXT_RUNNING_KEY = "fulltext_prepare_running:%s"
_FULLTEXT_RATE_KEY = "fulltext_prepare_rate:%s"
_FULLTEXT_RECENT_KEY = "fulltext_prepare_recent:%s"
_FULLTEXT_RETRY_KEY = "fulltext_prepare_retry:%s"


def _fulltext_job_key(user_id, job_id):
    return _FULLTEXT_JOB_KEY % (user_id, job_id)


def _canonical_hashes(hashes):
    return tuple(sorted(set(hashes or [])))


def _hashes_key(hashes):
    return hashlib.sha256("\n".join(_canonical_hashes(hashes)).encode("utf-8")).hexdigest()


def _prepare_payload(request):
    """Accept JSON, repeated form fields, or bracket form fields.

    Returns None for malformed JSON. A form that supplies both ``story_hashes``
    and ``story_hashes[]`` with different values gets an explicit marker so the
    caller rejects the conflict instead of silently picking one.
    """
    content_type = request.content_type or ""
    if "json" in content_type:
        try:
            data = jsonlib.loads(request.body.decode("utf-8") or "{}")
        except (UnicodeDecodeError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    if request.POST:
        payload = {}
        for key in request.POST:
            if key not in ("story_hashes", "story_hashes[]"):
                payload[key] = request.POST.get(key)
        present = [key for key in ("story_hashes", "story_hashes[]") if key in request.POST]
        if present:
            lists = [request.POST.getlist(key) for key in present]
            if len(lists) > 1 and any(values != lists[0] for values in lists[1:]):
                return {"__payload_error__": "conflicting_story_hashes"}
            payload["story_hashes"] = [value for values in lists for value in values]
        return payload

    try:
        data = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _normalize_hashes(raw):
    if raw is None:
        return None, "missing"
    if not isinstance(raw, list):
        return None, "invalid"
    hashes = []
    for value in raw:
        if not isinstance(value, str) or not value.strip():
            return None, "invalid"
        hashes.append(value.strip())
    hashes = list(dict.fromkeys(hashes))
    if not hashes:
        return None, "empty"
    if len(hashes) > FULLTEXT_PREPARE_MAX_ITEMS:
        return None, "too_many"
    return hashes, None


def _parse_time(value):
    if not value:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=datetime.timezone.utc)
        return parsed
    except (TypeError, ValueError):
        return None


def _job_age_seconds(job):
    updated = _parse_time(job.get("updated_at") or job.get("created_at"))
    if updated is None:
        return 0
    now = datetime.datetime.now(datetime.timezone.utc)
    return max(0, (now - updated).total_seconds())


def _job_is_active(job):
    return isinstance(job, dict) and job.get("state") in ("queued", "running")


def _job_is_stale(job):
    return _job_is_active(job) and _job_age_seconds(job) > FULLTEXT_PREPARE_STALE_SECONDS


def _stale_job(job):
    """Turn an abandoned queued/running job into a terminal, explained state."""
    job = dict(job)
    job["items"] = [dict(item) for item in (job.get("items") or []) if isinstance(item, dict)]
    for item in job.get("items") or []:
        if item.get("status") in ("queued", "running"):
            item["status"] = "not_attempted"
            item["reason"] = "stale_job"
            item["updated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    job["state"] = "failed"
    job["error_code"] = "stale_job"
    job["stale"] = True
    job["completed"] = sum(
        1 for entry in job.get("items") or []
        if entry.get("status") not in ("queued", "running")
    )
    return job


def _public_job(job):
    if not isinstance(job, dict):
        return None
    public = dict(job)
    public["items"] = [dict(item) for item in (job.get("items") or []) if isinstance(item, dict)]
    public["ttl_seconds"] = FULLTEXT_PREPARE_JOB_TTL
    if _job_is_stale(public):
        public = _stale_job(public)
        public["items"] = [dict(item) for item in (public.get("items") or [])]
    _reconcile_job_items(public)
    return public


def _reconcile_job_items(job):
    """Make terminal item states reflect the effective saved cache.

    ``original_text_z`` is only a blob.  A corrupt/empty blob is not a saved
    article, and a cache removed by an authoritative cleanup must not keep
    claiming success.  The worker's attempt outcome stays in ``attempt_*``;
    reconciliation only updates the current-cache dimension.
    """
    items = job.get("items") or []
    hashes = [
        item.get("story_hash") for item in items
        if item.get("status") not in ("queued", "running") and item.get("story_hash")
    ]
    if not hashes:
        return
    try:
        rows = {
            row.story_hash: row for row in MStory.objects.filter(
                story_hash__in=hashes[:FULLTEXT_PREPARE_MAX_ITEMS]
            ).only("story_hash", "original_text_z", "original_text_meta")
        }
    except Exception:
        return
    for item in items:
        if item.get("status") in ("queued", "running"):
            continue
        if "attempt_status" not in item:
            item["attempt_status"] = item.get("status")
            item["attempt_reason"] = item.get("reason")
        row = rows.get(item.get("story_hash"))
        if row is None:
            cache_state = {"available": False, "valid": False,
                           "verification": "unavailable", "reason": "cache_missing",
                           "cache_revision": "", "content_sha256": "", "chars": 0}
        else:
            meta = row.original_text_meta if isinstance(row.original_text_meta, dict) else {}
            cache_state = fulltext_cache.state(row.original_text_z, meta, verify=True)
        item["cache_revision"] = cache_state["cache_revision"]
        item["content_sha256"] = cache_state["content_sha256"]
        item["cache_valid"] = cache_state["valid"]
        item["cache_verification"] = cache_state["verification"]
        item["cache_chars"] = cache_state["chars"]
        has_text = bool(cache_state["available"] and cache_state["valid"])
        if has_text:
            if item.get("status") not in ("saved", "existing_fulltext"):
                item["original_status"] = item.get("status")
                item["original_reason"] = item.get("reason")
                item["status"] = "existing_fulltext"
                item["reason"] = "already_cached"
                item["reconciled"] = "cache_present"
                meta = row.original_text_meta if isinstance(row.original_text_meta, dict) else {}
                item["meta_status"] = meta.get("status")
                item["meta_reason"] = meta.get("reason")
        elif item.get("status") in ("saved", "existing_fulltext") or item.get("reconciled") == "cache_present":
            item["original_status"] = item.get("original_status") or item.get("status")
            item["original_reason"] = item.get("original_reason") or item.get("reason")
            item["status"] = "no_fulltext"
            item["reason"] = cache_state.get("reason") or "cache_missing"
            item["reconciled"] = "cache_missing"
        item["retry_class"] = fulltext_retry.classify(item.get("status"), item.get("reason"))

def _load_job(user_id, job_id):
    try:
        return cache.get(_fulltext_job_key(user_id, job_id))
    except Exception:
        return None


def _release_lease(user_id, job_id, lease_token):
    if not lease_token:
        return
    key = _FULLTEXT_RUNNING_KEY % user_id
    try:
        lease = cache.get(key)
        if (isinstance(lease, dict) and lease.get("job_id") == job_id
                and lease.get("lease_token") == lease_token):
            cache.delete(key)
    except Exception:
        pass


def _recent_job(user_id):
    try:
        recent_id = cache.get(_FULLTEXT_RECENT_KEY % user_id)
    except Exception:
        return None, "cache_unavailable"
    if not recent_id:
        return None, None
    job = _load_job(user_id, recent_id)
    if not isinstance(job, dict):
        try:
            cache.delete(_FULLTEXT_RECENT_KEY % user_id)
        except Exception:
            pass
        return None, "job_expired"
    return _public_job(job), None


@ajax_login_required
@json.json_view
def fulltext_prepare(request):
    """Queue, poll, or restore a small explicit full-text preparation batch."""
    if request.method != "POST":
        return dict(code=-1, message=gettext("Full-text preparation takes a POST."))
    payload = _prepare_payload(request)
    if payload is None:
        return dict(code=-1, error_code="malformed", message=gettext("Malformed request body."))
    if payload.get("__payload_error__"):
        return dict(code=-1, error_code="conflicting_story_hashes",
                    message=gettext("The story list was sent twice with different values."))

    job_id = str(payload.get("job_id") or "").strip()
    retry_of = str(payload.get("retry_of") or "").strip()
    if job_id:
        try:
            job = cache.get(_fulltext_job_key(request.user.pk, job_id))
        except Exception:
            return dict(code=-1, error_code="cache_unavailable",
                        message=gettext("Full-text preparation is temporarily unavailable."))
        if not isinstance(job, dict):
            return dict(code=-1, error_code="job_expired",
                        message=gettext("That full-text job expired."))
        public = _public_job(job)
        if public.get("stale"):
            try:
                cache.set(_fulltext_job_key(request.user.pk, job_id), public,
                          timeout=FULLTEXT_PREPARE_JOB_TTL)
                lease = cache.get(_FULLTEXT_RUNNING_KEY % request.user.pk)
                if isinstance(lease, dict) and lease.get("job_id") == job_id:
                    cache.delete(_FULLTEXT_RUNNING_KEY % request.user.pk)
            except Exception:
                pass
        return dict(code=1, job=public, job_id=job_id, state=public.get("state"),
                    stale=bool(public.get("stale")), ttl_seconds=FULLTEXT_PREPARE_JOB_TTL)

    if payload.get("recent"):
        job, error = _recent_job(request.user.pk)
        if error == "cache_unavailable":
            return dict(code=-1, error_code="cache_unavailable",
                        message=gettext("Full-text preparation is temporarily unavailable."))
        if error == "job_expired":
            return dict(code=1, job=None, state=None, expired=True,
                        message=gettext("That full-text job expired."))
        return dict(code=1, job=job, job_id=job.get("job_id") if job else None,
                    state=job.get("state") if job else None,
                    ttl_seconds=FULLTEXT_PREPARE_JOB_TTL)

    story_hashes, error = _normalize_hashes(payload.get("story_hashes"))
    if error == "too_many":
        return dict(code=-1, error_code="too_many",
                    message=gettext("Pick %(max)s stories or fewer.") % {
                        "max": FULLTEXT_PREPARE_MAX_ITEMS
                    })
    if error:
        return dict(code=-1, error_code=error, message=gettext("Pick a few stories first."))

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
        feed_title = Feed.objects.filter(pk=story.story_feed_id).values_list(
            "feed_title", flat=True
        ).first() or ""
        authorized.append((
            story.story_hash, story.story_feed_id, (story.story_title or "")[:200],
            (story.story_permalink or "")[:1000], (feed_title or "")[:200],
        ))

    canonical = _canonical_hashes([item[0] for item in authorized])
    retry_depth = 0
    if retry_of:
        try:
            previous_job = cache.get(_fulltext_job_key(request.user.pk, retry_of))
        except Exception:
            return dict(code=-1, error_code="cache_unavailable",
                        message=gettext("Full-text preparation is temporarily unavailable."))
        if not isinstance(previous_job, dict):
            return dict(code=-1, error_code="job_expired",
                        message=gettext("That full-text job expired."))
        previous_job = _public_job(previous_job)
        previous_items = {
            entry.get("story_hash"): entry for entry in previous_job.get("items") or []
            if isinstance(entry, dict)
        }
        invalid = [
            story_hash for story_hash in canonical
            if not previous_items.get(story_hash)
            or previous_items[story_hash].get("retry_class") != fulltext_retry.RETRYABLE
        ]
        if invalid:
            return dict(code=-1, error_code="not_retryable",
                        message=gettext("Some stories are not retryable in this job."))
        retry_depth = int(previous_job.get("retry_depth") or 0) + 1
        if retry_depth > FULLTEXT_PREPARE_MAX_RETRIES:
            return dict(code=-1, error_code="retry_limit",
                        message=gettext("This batch has reached its retry limit."))
    try:
        recent, recent_error = _recent_job(request.user.pk)
    except Exception:
        return dict(code=-1, error_code="cache_unavailable",
                    message=gettext("Full-text preparation is temporarily unavailable."))
    if recent_error == "cache_unavailable":
        return dict(code=-1, error_code="cache_unavailable",
                    message=gettext("Full-text preparation is temporarily unavailable."))
    if isinstance(recent, dict) and not retry_of:
        recent_hashes = _canonical_hashes([
            entry.get("story_hash") for entry in recent.get("items") or []
        ])
        if recent_hashes == canonical:
            recent_active = _job_is_active(recent)
            recent_all_saved = (
                recent.get("state") == "done"
                and all(entry.get("status") in ("saved", "existing_fulltext")
                        for entry in recent.get("items") or [])
            )
            if recent_active or recent_all_saved:
                return dict(code=1, job=recent, job_id=recent.get("job_id"),
                            state=recent.get("state"), deduplicated=True,
                            ttl_seconds=FULLTEXT_PREPARE_JOB_TTL)
            if recent_active and recent.get("state") == "queued" and recent.get("items"):
                # Different set while another batch is active.
                pass

    job_id = secrets.token_urlsafe(12)
    lease_token = secrets.token_urlsafe(12)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    job = {
        "job_id": job_id,
        "state": "queued",
        "total": len(authorized),
        "completed": 0,
        "items": [
            {"story_hash": story_hash, "feed_id": feed_id, "title": title,
             "permalink": permalink, "feed_title": feed_title,
             "status": "queued", "updated_at": None, "attempt_id": job_id}
            for story_hash, feed_id, title, permalink, feed_title in authorized
        ],
        "created_at": now,
        "updated_at": now,
        "attempt_id": job_id,
        "retry_of": retry_of or None,
        "retry_depth": retry_depth,
        "hashes_key": _hashes_key([item[0] for item in authorized]),
    }
    lease_key = _FULLTEXT_RUNNING_KEY % request.user.pk
    lease = {"job_id": job_id, "state": "queued", "lease_token": lease_token,
             "hashes_key": job["hashes_key"]}

    try:
        acquired = cache.add(lease_key, lease, timeout=FULLTEXT_PREPARE_JOB_TTL)
    except Exception:
        return dict(code=-1, error_code="cache_unavailable",
                    message=gettext("Full-text preparation is temporarily unavailable."))
    if not acquired:
        try:
            current_lease = cache.get(lease_key)
            current_job = _load_job(request.user.pk, (current_lease or {}).get("job_id")) \
                if isinstance(current_lease, dict) else None
        except Exception:
            return dict(code=-1, error_code="cache_unavailable",
                        message=gettext("Full-text preparation is temporarily unavailable."))
        if isinstance(current_job, dict) and _job_is_active(current_job):
            current_hashes = _canonical_hashes([
                entry.get("story_hash") for entry in current_job.get("items") or []
            ])
            if current_hashes == canonical:
                return dict(code=1, job=_public_job(current_job),
                            job_id=current_job.get("job_id"),
                            state=current_job.get("state"), deduplicated=True,
                            ttl_seconds=FULLTEXT_PREPARE_JOB_TTL)
            return dict(code=-1, error_code="batch_busy",
                        message=gettext("Another full-text job is running. Wait for it to finish."),
                        job_id=current_job.get("job_id"), state=current_job.get("state"))
        # A lease without an active job is stale. Remove only that exact lease,
        # then retry the atomic add once.
        try:
            if isinstance(current_lease, dict) and current_lease.get("job_id"):
                cache.delete(lease_key)
            acquired = cache.add(lease_key, lease, timeout=FULLTEXT_PREPARE_JOB_TTL)
        except Exception:
            return dict(code=-1, error_code="cache_unavailable",
                        message=gettext("Full-text preparation is temporarily unavailable."))
        if not acquired:
            return dict(code=-1, error_code="batch_busy",
                        message=gettext("Another full-text job is running. Wait for it to finish."))

    try:
        cache.set(_fulltext_job_key(request.user.pk, job_id), job,
                  timeout=FULLTEXT_PREPARE_JOB_TTL)
    except Exception:
        _release_lease(request.user.pk, job_id, lease_token)
        return dict(code=-1, error_code="cache_unavailable",
                    message=gettext("Full-text preparation is temporarily unavailable."))

    try:
        if retry_of and not cache.add(_FULLTEXT_RETRY_KEY % request.user.pk, 1,
                                      timeout=FULLTEXT_PREPARE_RETRY_SECONDS):
            try:
                cache.delete(_fulltext_job_key(request.user.pk, job_id))
            except Exception:
                pass
            _release_lease(request.user.pk, job_id, lease_token)
            return dict(code=-1, error_code="retry_cooldown",
                        message=gettext("Please wait a few seconds before retrying this batch."))
        if not cache.add(_FULLTEXT_RATE_KEY % request.user.pk, 1,
                         timeout=FULLTEXT_PREPARE_RATE_SECONDS):
            try:
                cache.delete(_fulltext_job_key(request.user.pk, job_id))
            except Exception:
                pass
            _release_lease(request.user.pk, job_id, lease_token)
            return dict(code=-1, error_code="rate_limited",
                        message=gettext("Please wait a few seconds before preparing more stories."))
        cache.set(_FULLTEXT_RECENT_KEY % request.user.pk, job_id,
                  timeout=FULLTEXT_PREPARE_JOB_TTL)
    except Exception:
        _release_lease(request.user.pk, job_id, lease_token)
        return dict(code=-1, error_code="cache_unavailable",
                    message=gettext("Full-text preparation is temporarily unavailable."))

    try:
        PrepareFulltextBatch.apply_async(
            args=(request.user.pk, job_id, [item[0] for item in authorized], lease_token),
            queue="update_feeds",
        )
    except Exception:
        job.update(state="failed", error_code="queue_unavailable",
                   updated_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
        for item in job["items"]:
            if item.get("status") == "queued":
                item.update(status="not_attempted", reason="queue_unavailable",
                            updated_at=job["updated_at"])
        job["completed"] = sum(
            1 for entry in job["items"] if entry.get("status") not in ("queued", "running")
        )
        try:
            cache.set(_fulltext_job_key(request.user.pk, job_id), job,
                      timeout=FULLTEXT_PREPARE_JOB_TTL)
            cache.delete(_FULLTEXT_RATE_KEY % request.user.pk)
        except Exception:
            pass
        _release_lease(request.user.pk, job_id, lease_token)
        return dict(code=-1, error_code="queue_unavailable",
                    message=gettext("Full-text preparation could not be queued."),
                    job_id=job_id, state="failed")

    return dict(code=1, job=job, job_id=job_id, state="queued",
                ttl_seconds=FULLTEXT_PREPARE_JOB_TTL)
