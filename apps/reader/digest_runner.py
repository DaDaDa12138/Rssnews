"""Background execution for digests too large to build inside one request.

The digest reads every story in the window, and a week of a few dozen feeds can be
thousands of stories. The request path only handles small windows; everything else
lands here, where the work can take minutes without hitting the web timeout.
"""

import datetime
import logging
import threading
import time
import uuid

import redis
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)
# A worker that died mid-digest leaves the row at "running" with no progress. After
# this long another delivery may take it over instead of being ignored forever.
STALE_AFTER = datetime.timedelta(minutes=15)


def _start_heartbeat_thread():
    """Refresh the heartbeat while a long digest runs.

    A single digest can exceed the 180 s TTL; without this the AI health probe
    would report a healthy, busy worker as dead.
    """
    stop = threading.Event()

    def loop():
        while not stop.wait(60):
            _ai_heartbeat("busy")

    threading.Thread(target=loop, name="ai-heartbeat", daemon=True).start()
    return stop


def _ai_heartbeat(state):
    """Mark the dedicated AI worker as alive; /_health/ai reads this key."""
    try:
        redis.Redis(connection_pool=settings.REDIS_POOL).set(
            settings.AI_WORKER_HEARTBEAT_KEY, "%s:%s" % (state, time.time()), ex=180
        )
    except Exception:  # noqa: BLE001 - a metrics write must never fail the digest
        logger.debug("could not write the AI heartbeat", exc_info=True)


LEASE_SECONDS = 120
LEASE_RENEW_SECONDS = 30


def _lease_owner():
    """A new identity per claim, not per process.

    Two deliveries in the same worker process must not share an owner string: the
    older execution would otherwise be able to pass the lease filter and overwrite
    the newer result.
    """
    import os
    import socket
    import uuid

    return "%s:%s:%s" % (socket.gethostname(), os.getpid(), uuid.uuid4().hex[:12])


def _claim(digest_id, owner):
    from django.db.models import Q

    from apps.reader.models import AIDigest

    now = timezone.now()
    claimable = (
        Q(status="pending")
        | Q(status="running", lease_expires_at__lt=now)
        | Q(status="running", lease_expires_at__isnull=True, started_at__lt=now - STALE_AFTER)
    )
    return (
        AIDigest.objects.filter(pk=digest_id, cancel_requested=False)
        .filter(claimable)
        .exclude(status__in=("done", "error", "cancelled"))
        .update(
            status="running",
            error="",
            started_at=now,
            lease_owner=owner,
            lease_expires_at=now + datetime.timedelta(seconds=LEASE_SECONDS),
        )
    )


def _start_lease_thread(digest_id, owner, cancelled):
    from apps.reader.models import AIDigest

    stop = threading.Event()

    def loop():
        while not stop.wait(LEASE_RENEW_SECONDS):
            now = timezone.now()
            renewed = AIDigest.objects.filter(
                pk=digest_id, lease_owner=owner, status="running"
            ).update(lease_expires_at=now + datetime.timedelta(seconds=LEASE_SECONDS))
            if not renewed:
                cancelled.set()
                return
            if AIDigest.objects.filter(pk=digest_id, cancel_requested=True).exists():
                cancelled.set()
                return

    threading.Thread(target=loop, name="digest-lease", daemon=True).start()
    return stop



def _mark_theme_failed(digest):
    """A theme-only child that died before applying must not leave parent pending."""
    if not digest.parent_id:
        return
    from apps.reader.models import AIDigest

    parent = AIDigest.objects.filter(pk=digest.parent_id, user_id=digest.user_id).first()
    if parent is None:
        return
    options = dict(parent.options or {})
    if options.get("themes_status") != "pending":
        return
    options.update({
        "themes_status": "failed", "themes_stale": True,
        "theme_error": "theme generation failed",
    })
    parent.options = options
    parent.save(update_fields=["options"])

LEDGER_SCHEMA_VERSION = 1
_LEDGER_PLAN_KEYS = (
    "calls", "map_calls", "merge_calls", "single_calls", "batches",
    "planned_count", "selected_stories", "readable_stories", "input_chars",
    "input_tokens", "max_output_tokens", "max_output_tokens_per_call",
    "estimated_tokens", "reasoning_reserve_tokens", "prompt_version",
    "planned_ids_hash",
)


def _owner_scope(user_id):
    """An anonymous, stable association; never the user id or a credential."""
    import hashlib
    import hmac

    secret = str(getattr(settings, "SECRET_KEY", "") or "")
    return hmac.new(
        secret.encode("utf-8"),
        ("r54-ai-digest-owner:%s" % user_id).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:16]


def _run_input_fingerprint(digest, options, groups):
    """Fingerprint the frozen inputs, not the article text itself."""
    import hashlib
    import json

    from apps.reader import ai_inputs

    hashes = sorted({
        getattr(story, "story_hash", "")
        for group in (groups or [])
        for story in (group.get("stories") or [])
        if getattr(story, "story_hash", "")
    })
    manifest_key = ""
    if digest.input_manifest:
        try:
            manifest_key = ai_inputs.manifest_key(digest.input_manifest)
        except Exception:  # noqa: BLE001 - a malformed legacy manifest must not break the receipt
            manifest_key = ""
    plan = options.get("plan") or {}
    payload = {
        "kind": digest.input_kind or "feed",
        "feed_ids": sorted(str(value) for value in (digest.feed_ids or [])),
        "window_hours": digest.window_hours,
        "since": digest.since.isoformat() if digest.since else "",
        "until": digest.until.isoformat() if digest.until else "",
        "manifest_key": manifest_key,
        "planned_ids_hash": plan.get("planned_ids_hash") or "",
        "sent_story_hashes": hashes,
        "language": options.get("output_language") or options.get("language") or "",
        "prompt_version": options.get("prompt_version") or "",
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _attempt_ledger_row(row):
    """One provider HTTP attempt with safe metadata only (no prompt/error body)."""
    created = row.created_at
    latency = int(row.latency_ms or 0)
    started = created - datetime.timedelta(milliseconds=latency) if created else None
    return {
        "attempt_id": row.request_id,
        "phase": row.stage or "unknown",
        "status": row.status,
        "http_status": row.http_status,
        "retry_index": row.retry_index,
        "started_at": started.isoformat() if started else "",
        "ended_at": created.isoformat() if created else "",
        "latency_ms": row.latency_ms,
        "usage_source": row.usage_source or "unknown",
        "may_have_billed": bool(row.may_have_billed),
        "tokens": {
            "prompt": row.prompt_tokens,
            "completion": row.completion_tokens,
            "total": row.total_tokens,
            "reasoning": row.reasoning_tokens,
        },
        "error_class": row.error_class or "",
    }


def _write_run_ledger(digest_id, run_id, started_at, status, groups=None, cached=None):
    """Persist the minimal run-scoped receipt on the digest row.

    Counts and token totals come from the provider attempts recorded for this
    exact job plus the budget events from this run's start time. Estimates stay
    in the plan section; reported usage is never mixed into it.
    """
    try:
        from apps.reader import ai_budget, ai_summary
        from apps.reader.models import AIDigest, AIProviderAttempt

        digest = AIDigest.objects.filter(pk=digest_id).first()
        if digest is None:
            return
        options = dict(digest.options or {})
        plan = options.get("plan") or {}
        rows = list(
            AIProviderAttempt.objects.filter(
                job_id=str(digest.pk), created_at__gte=started_at
            ).order_by("created_at", "pk")
        )
        actual = {"map": 0, "merge": 0, "single": 0, "theme": 0, "other": 0}
        reported = {"prompt": 0, "completion": 0, "total": 0, "reasoning": 0}
        provider_estimated = {"prompt": 0, "completion": 0, "total": 0, "reasoning": 0}
        usage_counts = {"reported": 0, "estimated": 0, "unknown": 0}
        unknown_cost = False
        for row in rows:
            stage = row.stage or "unknown"
            actual[stage if stage in actual else "other"] += 1
            source = row.usage_source or "unknown"
            bucket = reported if source == "provider" else (
                provider_estimated if source == "estimated" else None
            )
            if bucket is None:
                usage_counts["unknown"] += 1
                if row.may_have_billed:
                    unknown_cost = True
            else:
                usage_counts["reported" if source == "provider" else "estimated"] += 1
                bucket["prompt"] += int(row.prompt_tokens or 0)
                bucket["completion"] += int(row.completion_tokens or 0)
                bucket["total"] += int(row.total_tokens or 0)
                bucket["reasoning"] += int(row.reasoning_tokens or 0)
                if source == "provider" and row.total_tokens is None:
                    unknown_cost = True

        raw_events = ai_budget.ledger_events(digest.pk, since=started_at.timestamp())
        events = []
        seen = set()
        for event in raw_events:
            reservation_id = str(event.get("reservation_id") or "")
            dedupe_key = (event.get("event"), reservation_id)
            if reservation_id and dedupe_key in seen:
                continue
            if reservation_id:
                seen.add(dedupe_key)
            events.append({
                "event": event.get("event") or "",
                "tokens": int(event.get("tokens") or 0),
                "actual": int(event.get("actual")) if event.get("actual") is not None else None,
                "reservation_id": reservation_id,
                "category": event.get("category") or "",
                "automatic": bool(event.get("automatic")),
                "at": event.get("at"),
            })
        budget = {
            "events": events,
            "reserve_count": 0, "reserve_tokens": 0,
            "settle_count": 0, "settle_tokens": 0, "settle_actual_tokens": 0,
            "release_count": 0, "release_tokens": 0,
            "deny_count": 0, "unavailable_count": 0,
            "unknown_count": 0, "unknown_tokens": 0,
        }
        for event in events:
            kind = event["event"]
            tokens = int(event["tokens"] or 0)
            if kind == "reserve":
                budget["reserve_count"] += 1
                budget["reserve_tokens"] += tokens
            elif kind == "settle":
                budget["settle_count"] += 1
                budget["settle_tokens"] += tokens
                budget["settle_actual_tokens"] += int(event.get("actual") or 0)
            elif kind == "release":
                budget["release_count"] += 1
                budget["release_tokens"] += tokens
            elif kind == "deny":
                budget["deny_count"] += 1
            elif kind == "unavailable":
                budget["unavailable_count"] += 1
            elif kind == "unknown":
                budget["unknown_count"] += 1
                budget["unknown_tokens"] += tokens
        if budget["unknown_count"]:
            unknown_cost = True

        if cached is None:
            cached = bool(
                status == "done" and not rows
                and (digest.overview or digest.bullets)
                and not options.get("refresh")
            )
        identity = ai_summary.cache_identity()
        receipt = {
            "schema_version": LEDGER_SCHEMA_VERSION,
            "run_id": run_id,
            "logical_job_id": digest.pk,
            "feature": "ai_digest",
            "input_kind": digest.input_kind or "feed",
            "owner_scope": _owner_scope(digest.user_id),
            "input_fingerprint": _run_input_fingerprint(digest, options, groups or []),
            "target_language": options.get("output_language") or options.get("language") or "en",
            "model": {
                "name": identity.get("model") or "",
                "max_tokens": identity.get("max_tokens"),
                "max_input_chars": identity.get("max_input_chars"),
                "prompt_version": identity.get("prompt_version") or "",
            },
            "plan": {key: plan.get(key) for key in _LEDGER_PLAN_KEYS if key in plan},
            "actual": {
                "attempts": len(rows),
                "map": actual["map"],
                "merge": actual["merge"],
                "single": actual["single"],
                "theme": actual["theme"],
                "other": actual["other"],
                "summary": actual["single"] + actual["theme"],
                "chunk": actual["map"],
            },
            "attempts": [_attempt_ledger_row(row) for row in rows],
            "tokens": {
                "plan_estimated": plan.get("estimated_tokens"),
                "reported": reported,
                "provider_estimated": provider_estimated,
                "usage_counts": usage_counts,
                "unknown_cost": bool(unknown_cost),
                "may_have_billed_attempts": sum(1 for row in rows if row.may_have_billed),
            },
            "budget": budget,
            "cache_hit": bool(cached),
            "status": status,
            "started_at": started_at.isoformat(),
            "finished_at": timezone.now().isoformat(),
        }
        options["ledger"] = receipt
        AIDigest.objects.filter(pk=digest_id).update(options=options)
    except Exception:  # noqa: BLE001 - a receipt must never fail a completed digest
        logger.warning("could not persist the digest run ledger", exc_info=True)


def _persist_run_extras(digest, groups):
    """Persist the audit after the result write.

    The request path and the worker both call ``finish_digest``. Keeping this
    merge in the runner means a background execution still records exactly
    which stories were sent even if a stale worker imported an older result
    writer. The merge is intentionally a separate atomic update: it must not
    overwrite status, lease, or content written by ``finish_digest``.
    """
    from apps.reader import ai_summary
    from apps.reader.models import AIDigest

    hashes = []
    for group in groups or []:
        for story in group.get("stories") or []:
            story_hash = getattr(story, "story_hash", "")
            if story_hash:
                hashes.append(story_hash)
    hashes = sorted(set(hashes))
    options = dict(digest.options or {})
    options.setdefault("prompt_version", ai_summary.DIGEST_PROMPT_VERSION)
    if not options.get("sent"):
        options["sent"] = {
            "sent_count": len(hashes),
            "sent_story_hashes": hashes,
            "truncated": False,
        }
    options["citation_audit"] = ai_summary.citation_audit(
        digest.bullets or [], set(hashes)
    )
    AIDigest.objects.filter(pk=digest.pk).update(options=options)


def _research_previous_answer(digest, options, input_stats):
    """Revalidate the frozen research selection and any quoted parent answer."""
    from apps.reader import ai_summary, research
    from apps.reader.models import AIDigest

    manifest = digest.input_manifest or {}
    filters = manifest.get("filters") or {}
    if filters.get("context_version") != research.CONTEXT_VERSION:
        raise ai_summary.AISummaryError(-1, "this research job uses an obsolete context policy")
    expected = len(manifest.get("story_hashes") or [])
    if input_stats.get("changed") or input_stats.get("notes_changed") or input_stats.get("notes_added"):
        raise ai_summary.AISummaryError(
            -1, "the selected documents or your notes changed; start a new research question"
        )
    if input_stats.get("used", 0) != expected:
        raise ai_summary.AISummaryError(-1, "the selected documents are no longer available")

    parent_id = options.get("parent_id")
    if not parent_id:
        return None
    if options.get("context_reset"):
        # The reader explicitly dropped private context. The public documents
        # remain enough to answer even if the parent row was deleted meanwhile.
        return None
    parent = AIDigest.objects.filter(
        pk=parent_id, user_id=digest.user_id, input_kind="research", status="done"
    ).first()
    if parent is None:
        raise ai_summary.AISummaryError(-1, "the parent research answer is not available")
    expected_digest = filters.get("previous_digest") or ""
    if expected_digest and research.digest_text(parent.overview or "") != expected_digest:
        raise ai_summary.AISummaryError(-1, "the parent research answer changed")
    return parent.overview

def _checkpoint_options(digest, groups, batch_events):
    """Options for valid batches already seen, without ending the run."""
    from apps.reader.views.ai_digest import _digest_items_and_coverage

    partial_options = dict(digest.options or {})
    rows = (partial_options.get("coverage_input") or {}).get("rows") or []
    mode = partial_options.get("digest_mode") or ""
    if digest.input_kind != "feed" or mode not in ("full", "fast") or not rows:
        return None
    summaries = {}
    reports = []
    for batch in batch_events:
        for story_hash, row in (batch.get("items") or {}).items():
            if story_hash not in summaries:
                summaries[story_hash] = row
        reports.append({k: v for k, v in batch.items() if k != "items"})
    result = {
        "overview": "", "bullets": [], "lines": [], "fallback": False,
        "item_summaries": summaries, "batch_results": reports,
        "partial": True, "partial_reasons": ["running"], "parse_failed": False,
    }
    items, coverage = _digest_items_and_coverage(
        groups, result, digest, terminal_status="running"
    )
    partial_options.update({
        "items": items, "coverage": coverage,
        "checkpoint": {
            "batch_count": len(reports),
            "valid": coverage["valid"],
            "updated_at": timezone.now().isoformat(),
        },
        "input_audit": {
            "sent_ids": sorted({h for batch in reports for h in (batch.get("input_ids") or [])}),
            "batch_results": reports, "partial_reasons": ["running"],
        },
    })
    return {"options": partial_options}


def run_digest(digest_id):
    from apps.reader import ai_budget, ai_inputs, ai_language, ai_summary
    from apps.reader.models import AIDigest
    from apps.reader.views.ai_digest import (
        DigestCancelled,
        LeaseLost,
        _digest_items_and_coverage,
        _window_label,
        collect_groups,
        finish_digest,
        finish_question,
        finish_research,
        finish_theme_digest,
    )

    digest = AIDigest.objects.filter(pk=digest_id).first()
    if digest is None:
        return "missing"
    if digest.status in ("done", "error", "cancelled"):
        return "already %s" % digest.status

    owner = _lease_owner()
    if not _claim(digest.pk, owner):
        # Another delivery owns a live lease; ACKS_LATE makes this normal.
        return "already running"

    # Server-derived category: a scheduled digest consumes the automatic
    # subquota; every manual/feed/question/scope digest keeps the global only.
    category_token = ai_budget.set_category(
        "scheduled" if digest.input_kind == "scheduled" else "manual"
    )
    attempt_token = ai_summary.set_attempt_job(digest.pk)
    run_id = uuid.uuid4().hex
    run_started_at = timezone.now()
    ledger_token = ai_budget.set_ledger_job(digest.pk)
    options = digest.options or {}
    partial_buffer = []
    groups = []
    batch_events = []

    def partial_fields(status):
        """Keep the text the reader already saw when a run stops mid-stream.

        It is deliberately stored as an overview-only fallback: a partial stream
        has no trustworthy bullet/citation structure, and inventing one would be
        worse than showing exactly what arrived. Entities are preserved.
        """
        text = "".join(partial_buffer)
        text = ai_summary.INCOMPLETE_CITATION_RE.sub(
            "", ai_summary.CITATION_RE.sub("", text or "")
        )
        text = ai_summary.clean_model_text(text)
        partial_options = dict(digest.options or {})
        partial_options.update({
            "partial": True,
            "fallback": True,
            "finish_reason": status,
        })
        fields = {"overview": text, "bullets": [], "sections": []}
        mode = partial_options.get("digest_mode") or ""
        rows = (partial_options.get("coverage_input") or {}).get("rows") or []
        if digest.input_kind == "feed" and mode in ("full", "fast") and rows:
            summaries = {}
            reports = []
            for batch in batch_events:
                for story_hash, row in (batch.get("items") or {}).items():
                    if story_hash not in summaries:
                        summaries[story_hash] = row
                reports.append({k: v for k, v in batch.items() if k != "items"})
            result = {
                "overview": text, "bullets": [], "lines": [], "fallback": True,
                "item_summaries": summaries, "batch_results": reports,
                "partial": True, "partial_reasons": [status], "parse_failed": False,
            }
            items, coverage = _digest_items_and_coverage(
                groups, result, digest, terminal_status=status
            )
            partial_options.update({
                "items": items, "coverage": coverage,
                "input_audit": {
                    "sent_ids": sorted({h for batch in reports for h in (batch.get("input_ids") or [])}),
                    "batch_results": reports, "partial_reasons": [status],
                },
            })
        if not text and not partial_options.get("items"):
            return {}
        fields["options"] = partial_options
        return fields

    def checkpoint_fields():
        """Options for the valid batches already persisted, without ending the run."""
        return _checkpoint_options(digest, groups, batch_events)

    def persist_checkpoint():
        """Persist each verified batch before the next one can overwrite the stream."""
        fields = checkpoint_fields()
        if not fields:
            return
        updated = AIDigest.objects.filter(
            pk=digest.pk, lease_owner=owner, status="running",
            cancel_requested=False,
        ).update(**fields)
        if not updated:
            if AIDigest.objects.filter(pk=digest.pk, cancel_requested=True).exists():
                raise DigestCancelled()
            raise LeaseLost()

    def terminal_failure(error_message):
        """Atomically prefer a reader cancel over a late provider failure.

        The cancel flag can arrive between the check and the write.  Both
        updates therefore carry a predicate on cancel_requested; if the error
        update loses that predicate, the loop retries and the cancel update
        wins instead of rewriting the reader's intent as an error.
        """
        for _attempt in range(4):
            cancelled_fields = partial_fields("cancelled")
            if AIDigest.objects.filter(
                pk=digest.pk, lease_owner=owner, status="running",
                cancel_requested=True,
            ).update(
                status="cancelled", error="cancelled by the reader",
                lease_owner="", lease_expires_at=None, **cancelled_fields
            ):
                _write_run_ledger(digest.pk, run_id, run_started_at, "cancelled", groups=groups)
                return "cancelled"
            error_fields = partial_fields("error")
            if AIDigest.objects.filter(
                pk=digest.pk, lease_owner=owner, status="running",
                cancel_requested=False,
            ).update(
                status="error", error=error_message[:250],
                lease_owner="", lease_expires_at=None, **error_fields
            ):
                _write_run_ledger(digest.pk, run_id, run_started_at, "error", groups=groups)
                return "error"
            row = AIDigest.objects.filter(pk=digest.pk).values(
                "status", "lease_owner"
            ).first()
            if (not row or row["status"] != "running"
                    or row["lease_owner"] != owner):
                return None
        return None

    language_token = ai_language.set_output_language(
        ai_language.resolve(explicit=options.get("output_language") or options.get("language"), fallback="en")
    )
    campaign_token = ai_budget.set_campaign_user(digest.user_id)
    cancelled = threading.Event()
    _ai_heartbeat("busy")
    heartbeat_stop = _start_heartbeat_thread()
    lease_stop = _start_lease_thread(digest.pk, owner, cancelled)
    try:
        if not ai_budget.campaign_admit_job(digest.pk, digest.user_id):
            raise ai_summary.AISummaryError(
                429, "this test campaign has reached its job, attempt or token cap"
            )
        if AIDigest.objects.filter(pk=digest.pk, cancel_requested=True).exists():
            raise DigestCancelled()
        if options.get("theme_only"):
            finish_theme_digest(digest, owner=owner)
            digest.refresh_from_db()
            _write_run_ledger(digest.pk, run_id, run_started_at, "done", groups=groups)
            AIDigest.objects.filter(pk=digest.pk, lease_owner=owner).update(
                lease_owner="", lease_expires_at=None
            )
            return "done"

        input_stats = {}
        if digest.input_manifest:
            if digest.input_kind == "research":
                from apps.reader import research

                groups, input_stats = research.groups_from_manifest(
                    digest.input_manifest, digest.user,
                    include_notes=(options or {}).get("include_notes"),
                )
            else:
                groups, input_stats = ai_inputs.groups_from_manifest(
                    digest.input_manifest, digest.user
                )
            if digest.input_kind == "research":
                input_stats["previous_available"] = bool(
                    _research_previous_answer(digest, options, input_stats)
                )
            if input_stats:
                options = {**options, "input_stats": input_stats}
                AIDigest.objects.filter(
                    pk=digest.pk, lease_owner=owner, status="running", cancel_requested=False
                ).update(options=options)
        else:
            # Legacy rows created before manifests: keep the old behaviour.
            groups = collect_groups(digest.user_id, digest.feed_ids, digest.since, digest.until, options)
        if cancelled.is_set():
            raise DigestCancelled()
        rows = (options.get("coverage_input") or {}).get("rows") or []
        empty_full = (
            digest.input_kind == "feed"
            and options.get("digest_mode") in ("full", "fast")
            and bool(rows)
        )
        if not groups and not empty_full:
            updated = AIDigest.objects.filter(
                pk=digest.pk, lease_owner=owner, status="running"
            ).update(
                status="error", error="no submitted stories are still available",
                lease_owner="", lease_expires_at=None,
            )
            if not updated:
                return "lease lost"
            digest.refresh_from_db()
            _write_run_ledger(digest.pk, run_id, run_started_at, "error", groups=groups)
            digest.refresh_from_db()
            from apps.reader import scheduling

            scheduling.on_digest_terminal(digest, "error")
            return "empty"

        total = sum(len(group["stories"]) for group in groups)
        AIDigest.objects.filter(
            pk=digest.pk, lease_owner=owner, status="running", cancel_requested=False
        ).update(story_count=total)

        def progress(done, total_batches):
            if cancelled.is_set():
                raise DigestCancelled()
            updated = AIDigest.objects.filter(
                pk=digest.pk, lease_owner=owner, status="running", cancel_requested=False
            ).update(progress_done=done, progress_total=total_batches)
            if not updated:
                if AIDigest.objects.filter(pk=digest.pk, cancel_requested=True).exists():
                    raise DigestCancelled()
                raise LeaseLost()

        key_options = dict(options)
        key_options["input_kind"] = digest.input_kind or "feed"
        if digest.input_manifest:
            actual_hashes = [
                story.story_hash for group in groups for story in group["stories"]
            ]
            effective_manifest = dict(digest.input_manifest)
            effective_manifest["story_hashes"] = actual_hashes
            effective_manifest["count"] = len(actual_hashes)
            key_options["manifest"] = actual_hashes
            key_options["manifest_key"] = ai_inputs.manifest_key(effective_manifest)
        key_options.update(ai_summary.cache_identity())
        key = "%s:%s" % (
            digest.user_id,
            ai_summary.digest_key(digest.feed_ids, digest.window_hours, None, None, key_options),
        )
        if options.get("stream") and digest.input_kind not in ("question", "research"):
            from apps.reader import digest_stream

            label = _window_label(digest.window_hours)
            digest_mode = options.get("digest_mode") or ai_summary.DIGEST_MODE_LEGACY
            result = None
            cached_hit = None
            pending = []
            last_flush = time.monotonic()
            sent_count = sum(len(group.get("stories") or []) for group in groups)

            def flush_delta():
                nonlocal last_flush
                if pending:
                    digest_stream.publish(digest.pk, {
                        "type": "content_delta", "text": "".join(pending),
                        "story_count": sent_count,
                    })
                    pending.clear()
                last_flush = time.monotonic()

            digest_stream.publish(digest.pk, {
                "type": "preparing", "stage": "preparing",
                "story_count": sent_count,
                "feed_count": len(groups),
                "window_hours": digest.window_hours,
            })
            for event in ai_summary.summarize_overview_stream(
                groups, label, key, refresh=bool(options.get("refresh")),
                depth=options.get("depth"),
                full=digest_mode in (ai_summary.DIGEST_MODE_FULL, ai_summary.DIGEST_MODE_FAST),
                parent_id=digest.parent_id,
                language=options.get("output_language") or ai_language.current(),
                resume_items=(options.get("items") if options.get("checkpoint") and not options.get("refresh") else None),
            ):
                if cancelled.is_set():
                    flush_delta()
                    raise DigestCancelled()
                stage = event.get("stage")
                if stage == "progress":
                    progress(event.get("done", 0), event.get("total", 0))
                    flush_delta()
                    done, total_batches = event.get("done", 0), event.get("total", 0)
                    phase = "synthesis" if total_batches <= 1 or done >= total_batches else "analysing"
                    digest_stream.publish(digest.pk, {
                        "type": "progress", "stage": phase, "phase": phase,
                        "done": done, "total": total_batches,
                        "story_count": sent_count,
                    })
                elif stage == "batch":
                    batch_events.append(event.get("batch") or {})
                    persist_checkpoint()
                elif stage == "delta":
                    piece = event.get("text") or ""
                    pending.append(piece)
                    partial_buffer.append(piece)
                    if event.get("flush") or sum(len(piece) for piece in pending) >= 120 or time.monotonic() - last_flush >= 0.12:
                        flush_delta()
                elif stage == "result":
                    result = event.get("result")
                    if event.get("cached") is not None:
                        cached_hit = bool(event.get("cached"))
                    elif isinstance(result, dict) and result.get("cached") is not None:
                        cached_hit = bool(result.get("cached"))
                    flush_delta()
            flush_delta()
            if result is None:
                raise ai_summary.AISummaryError(-1, "the AI endpoint returned nothing")
            digest_stream.publish(digest.pk, {
                "type": "finalizing", "stage": "finalizing",
                "story_count": sent_count,
            })
            finish_digest(
                digest, groups, label, key,
                refresh=bool(options.get("refresh")),
                progress=progress, owner=owner, result=result,
            )
            digest.refresh_from_db()
            _persist_run_extras(digest, groups)
            digest.refresh_from_db()
            _write_run_ledger(
                digest.pk, run_id, run_started_at, "done",
                groups=groups, cached=cached_hit,
            )
            digest.refresh_from_db()
            digest_stream.publish(digest.pk, {
                "type": "completed",
                "digest": digest.summary_dict(),
                "partial": bool(result.get("partial")),
            })
        elif digest.input_kind == "research":
            from apps.reader import digest_stream

            question = (options or {}).get("question") or ""
            coverage = (options or {}).get("coverage") or _window_label(digest.window_hours)
            previous = _research_previous_answer(digest, options, input_stats)
            result = None
            cached_hit = None
            pending = []
            last_flush = time.monotonic()

            def flush_research():
                nonlocal last_flush
                if pending:
                    digest_stream.publish(digest.pk, {
                        "type": "content_delta", "text": "".join(pending),
                        "story_count": total,
                    })
                    pending.clear()
                last_flush = time.monotonic()

            digest_stream.publish(digest.pk, {
                "type": "preparing", "stage": "preparing",
                "story_count": total, "feed_count": len(groups),
                "coverage": coverage,
            })
            for event in ai_summary.summarize_research_stream(
                groups, question, coverage, key,
                refresh=bool((options or {}).get("refresh")),
                previous=previous,
            ):
                if cancelled.is_set():
                    flush_research()
                    raise DigestCancelled()
                stage = event.get("stage")
                if stage == "progress":
                    progress(event.get("done", 0), event.get("total", 1))
                elif stage == "delta":
                    piece = event.get("text") or ""
                    pending.append(piece)
                    partial_buffer.append(piece)
                    if sum(len(piece) for piece in pending) >= 120 or time.monotonic() - last_flush >= 0.12:
                        flush_research()
                elif stage == "result":
                    result = event.get("result")
                    if event.get("cached") is not None:
                        cached_hit = bool(event.get("cached"))
                    elif isinstance(result, dict) and result.get("cached") is not None:
                        cached_hit = bool(result.get("cached"))
                    flush_research()
            flush_research()
            if result is None:
                raise ai_summary.AISummaryError(-1, "the AI endpoint returned nothing")
            digest_stream.publish(digest.pk, {
                "type": "finalizing", "stage": "finalizing", "story_count": total,
            })
            finish_research(
                digest, groups, question, coverage, key, result, owner=owner
            )
            digest.refresh_from_db()
            _write_run_ledger(
                digest.pk, run_id, run_started_at, "done",
                groups=groups, cached=cached_hit,
            )
            digest.refresh_from_db()
            digest_stream.publish(digest.pk, {
                "type": "completed",
                "digest": digest.summary_dict(),
                "partial": bool(result.get("partial")),
            })
        elif digest.input_kind == "question":
            finish_question(
                digest,
                groups,
                (options or {}).get("question") or "",
                (options or {}).get("coverage") or _window_label(digest.window_hours),
                key,
                refresh=bool((options or {}).get("refresh")),
                progress=progress,
                owner=owner,
            )
            digest.refresh_from_db()
            _write_run_ledger(digest.pk, run_id, run_started_at, "done", groups=groups)
        else:
            finish_digest(
                digest,
                groups,
                _window_label(digest.window_hours),
                key,
                refresh=bool((options or {}).get("refresh")),
                progress=progress,
                owner=owner,
            )
            digest.refresh_from_db()
            _persist_run_extras(digest, groups)
            digest.refresh_from_db()
            _write_run_ledger(digest.pk, run_id, run_started_at, "done", groups=groups)
        AIDigest.objects.filter(pk=digest.pk, lease_owner=owner).update(
            lease_owner="", lease_expires_at=None
        )
        return "done"
    except DigestCancelled:
        fields = partial_fields("cancelled")
        updated = AIDigest.objects.filter(
            pk=digest.pk, lease_owner=owner, status="running"
        ).update(
            status="cancelled", error="cancelled by the reader", lease_owner="",
            lease_expires_at=None, **fields
        )
        if not updated:
            return "lease lost"
        digest.refresh_from_db()
        _write_run_ledger(digest.pk, run_id, run_started_at, "cancelled", groups=groups)
        digest.refresh_from_db()
        from apps.reader import scheduling

        scheduling.on_digest_terminal(digest, "cancelled")
        if options.get("stream"):
            from apps.reader import digest_stream

            digest_stream.publish(digest.pk, {
                "type": "canceled", "digest_id": digest.pk, "status": "cancelled",
                "digest": digest.summary_dict(),
            })
        return "cancelled"
    except LeaseLost:
        # Another worker took the expired lease; this run must not write its result.
        return "lease lost"
    except ai_summary.AISummaryError as error:
        # A cancellation can win while the provider is failing. The conditional
        # update in terminal_failure makes the reader's terminal intent win.
        status = terminal_failure(str(error.message))
        if status is None:
            return "lease lost"
        if options.get("theme_only"):
            _mark_theme_failed(digest)
        message = "cancelled by the reader" if status == "cancelled" else str(error.message)[:250]
        digest.refresh_from_db()
        from apps.reader import scheduling

        scheduling.on_digest_terminal(digest, status)
        if options.get("stream"):
            from apps.reader import digest_stream

            if status == "cancelled":
                digest_stream.publish(digest.pk, {
                    "type": "canceled", "digest_id": digest.pk, "status": "cancelled",
                    "digest": digest.summary_dict(),
                })
            else:
                digest_stream.publish(digest.pk, {
                    "type": "failed", "digest_id": digest.pk, "status": "error",
                    "message": message, "digest": digest.summary_dict(),
                })
        return ("%s: %s" % (status, error.message))[:300]
    except Exception as error:  # noqa: BLE001 - the page must see a reason, not a 500
        logger.exception("digest %s failed", digest_id)
        status = terminal_failure("the digest failed")
        if status is None:
            return "lease lost"
        if options.get("theme_only"):
            _mark_theme_failed(digest)
        message = "cancelled by the reader" if status == "cancelled" else "the digest failed"
        digest.refresh_from_db()
        from apps.reader import scheduling

        scheduling.on_digest_terminal(digest, status)
        if options.get("stream"):
            from apps.reader import digest_stream

            if status == "cancelled":
                digest_stream.publish(digest.pk, {
                    "type": "canceled", "digest_id": digest.pk, "status": "cancelled",
                    "digest": digest.summary_dict(),
                })
            else:
                digest_stream.publish(digest.pk, {
                    "type": "failed", "digest_id": digest.pk, "status": "error",
                    "message": message, "digest": digest.summary_dict(),
                })
        return "error: %s" % error
    finally:
        ai_budget.reset_campaign_user(campaign_token)
        ai_language.reset_output_language(language_token)
        ai_summary.reset_attempt_job(attempt_token)
        ai_budget.reset_category(category_token)
        ai_budget.reset_ledger_job(ledger_token)
        lease_stop.set()
        heartbeat_stop.set()
        _ai_heartbeat("idle")
