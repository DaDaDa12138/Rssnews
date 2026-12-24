"""Reliable article translation on the existing AI queue.

R13 translated a flat paragraph list in one request and silently fell back to the
original text for missing paragraphs.  R14 makes the unit a stable block, keeps
partial coverage explicit, and runs long articles in bounded batches so one
timeout cannot lose the whole article.  The same provider budget, attempt ledger,
translation cache and AI worker are used; there is no second AI service.
"""

import datetime
import hashlib
import json
import logging
import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.reader import ai_blocks, ai_budget, ai_content, ai_language, ai_inputs, ai_summary
from apps.reader.models import TranslationCache, TranslationJob, UserSubscription
from apps.rss_feeds.models import MStarredStory, MStory

logger = logging.getLogger(__name__)

TRANSLATION_VERSION = "r54-2026-12-24"
PROMPT_VERSION = "r54-blocks-table-1"
MAX_BATCH_CHARS = 4500
MAX_BATCH_BLOCKS = 8
SYNC_CHARS = 3200
SYNC_BLOCKS = 8
MAX_OUTPUT_TOKENS = 8000
LEASE_SECONDS = 180
STALE_AFTER = datetime.timedelta(minutes=20)


class TranslationCancelled(Exception):
    pass


def _config(input_chars=0):
    base = ai_summary.get_config()
    if not base.usable:
        raise ai_summary.AISummaryError(-1, "AI translation is not configured")
    needed = 1200 + max(0, int(input_chars)) // 2
    max_tokens = max(1600, min(MAX_OUTPUT_TOKENS, needed))
    return ai_summary.AIConfig(
        base.enabled, base.base_url, base.api_key, base.model, base.timeout,
        max_tokens, base.max_input_chars, base.source,
    )


def source_version(story, target):
    return hashlib.sha256(
        ("%s\x00%s\x00%s" % (story.story_hash, ai_inputs.content_fingerprint(story), target)).encode("utf-8")
    ).hexdigest()[:40]


def _can_read(user, story):
    """The same access rule as the translate view; a job may not outlive it."""
    if user is None or story is None:
        return False
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return False
    if UserSubscription.objects.filter(user=user, feed_id=story.story_feed_id).exists():
        return True
    return MStarredStory.objects.filter(user_id=user.pk, story_hash=story.story_hash).exists()


def job_binding(job, user=None, story_hash=None, target_language=None):
    """Check that a job's owner, story, language and stored result agree.

    The result carries its own story_hash/source_version so a job row whose
    JSON was replaced or copied from another article cannot be rendered or
    resumed under this story.  Callers fail closed on the returned reason.
    """
    if job is None or job.pk is None:
        return False, "translation job is missing"
    if not job.user_id:
        return False, "translation job has no owner"
    if user is not None and job.user_id != getattr(user, "pk", None):
        return False, "translation job owner mismatch"
    if story_hash is not None and job.story_hash != story_hash:
        return False, "translation job story mismatch"
    if target_language is not None:
        expected = ai_language.normalize(target_language) or target_language
        if (ai_language.normalize(job.target_language) or job.target_language) != expected:
            return False, "translation job language mismatch"
    result = job.result
    if not isinstance(result, dict):
        return False, "translation job result is malformed"
    if result.get("story_hash") != job.story_hash:
        return False, "translation job result story mismatch"
    if result.get("source_version") != job.source_version:
        return False, "translation job result version mismatch"
    if result.get("target_language"):
        if (ai_language.normalize(result.get("target_language")) or result.get("target_language")) != (
            ai_language.normalize(job.target_language) or job.target_language
        ):
            return False, "translation job result language mismatch"
    blocks = result.get("blocks")
    if not isinstance(blocks, list):
        return False, "translation job blocks are malformed"
    seen = set()
    for block in blocks:
        if not isinstance(block, dict):
            return False, "translation job block is malformed"
        block_id = block.get("id")
        if not isinstance(block_id, str) or not block_id or block_id in seen:
            return False, "translation job block id is malformed"
        seen.add(block_id)
        if not isinstance(block.get("type"), str) or not block.get("type"):
            return False, "translation job block type is malformed"
        if not isinstance(block.get("text", ""), str) or not isinstance(block.get("translated_text", ""), str):
            return False, "translation job block text is malformed"
        cells = block.get("cells")
        if cells is not None and not (isinstance(cells, list) and all(isinstance(cell, str) for cell in cells)):
            return False, "translation job table cells are malformed"
    return True, ""


def _valid_translations(got, blocks):
    """Keep only wanted ids with non-empty strings and aligned table cells."""
    if not isinstance(got, dict):
        return {}
    wanted = {block["id"]: block for block in blocks}
    clean = {}
    for block_id, value in got.items():
        block = wanted.get(block_id)
        if block is None or not isinstance(value, str) or not value.strip():
            continue
        if block.get("type") == "table_row":
            cells = block.get("cells") or []
            if cells and len(value.split("|")) != len(cells):
                continue
        clean[block_id] = value.strip()
    return clean


def _batch_key(blocks, title, target, model):
    payload = {
        "version": TRANSLATION_VERSION,
        "prompt": PROMPT_VERSION,
        "target": target,
        "model": model,
        "title": title,
        "blocks": [[block["id"], block.get("text") or ""] for block in blocks],
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _cache_get(key, target):
    row = TranslationCache.objects.filter(text_hash=key, target_lang="ai:" + target).first()
    if row is None:
        return None
    try:
        data = json.loads(row.translation)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _cache_put(key, target, source_language, data):
    TranslationCache.objects.update_or_create(
        text_hash=key,
        target_lang="ai:" + target,
        defaults={
            "source_lang": (source_language or "")[:16],
            "translation": json.dumps(data, ensure_ascii=False),
        },
    )


def _prompt(title, blocks, target):
    name = ai_language.language_name(target)
    payload = []
    for block in blocks:
        item = {"id": block["id"], "type": block["type"], "text": block.get("text") or ""}
        if block.get("type") == "table_row" and block.get("cells"):
            item["cells"] = block["cells"]
        payload.append(item)
    return (
        "Translate this news article into %s (%s). Return ONLY valid JSON with this shape: "
        '{"title": "translated title", "blocks": [{"id": "b1", "text": "translated text"}]}. '
        "Translate every block; keep the same ids, order and count. Do not merge, split, omit, "
        "summarize or add facts. Preserve names, numbers, units, code, URLs and direct quotations. "
        "For table_row blocks, translate each cell separately and keep the same number of cells; "
        'return them joined with " | " (the number of parts must equal the number of cells). '
        "Do not translate code blocks. If text is already in %s, keep it unchanged.\n\n"
        "Title: %s\n\nBlocks:\n%s"
    ) % (name, target, name, title, json.dumps(payload, ensure_ascii=False))


def _parse(text, title, blocks):
    raw = (text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    if not raw:
        raise ai_summary.AISummaryError(-1, "the translation response was empty")
    start, end = raw.find("{"), raw.rfind("}")
    if start >= 0 and end > start:
        raw = raw[start:end + 1]
    try:
        data = json.loads(raw)
    except ValueError:
        raise ai_summary.AISummaryError(-1, "the translation response was not valid JSON")
    if not isinstance(data, dict):
        raise ai_summary.AISummaryError(-1, "the translation response was not valid JSON")
    out_title = data.get("title")
    if not isinstance(out_title, str) or not out_title.strip():
        out_title = ""
    items = data.get("blocks")
    if not isinstance(items, list):
        items = []
    wanted = {block["id"]: block for block in blocks}
    got = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        block_id = item.get("id")
        value = item.get("text")
        if block_id in wanted and isinstance(value, str) and value.strip() and block_id not in got:
            got[block_id] = value.strip()
    return out_title.strip(), got


def _run_batch(title, blocks, target, source_language, refresh=False):
    config = _config(sum(len(block.get("text") or "") for block in blocks) + len(title))
    key = _batch_key(blocks, title, target, config.model)
    if not refresh:
        cached = _cache_get(key, target)
        if cached:
            cached_title = cached.get("title") if isinstance(cached.get("title"), str) else ""
            cached_blocks = _valid_translations(cached.get("blocks"), blocks)
            if cached_blocks:
                return {
                    "title": cached_title,
                    "blocks": cached_blocks,
                    "cached": True,
                    "model": cached.get("model") or config.model,
                }
    token = ai_language.set_output_language(target)
    try:
        text = ai_summary.call_model(
            _prompt(title, blocks, target),
            system=(
                "You are a precise news translator. Translate faithfully; never summarize, "
                "editorialize, merge, split or omit a block. Return only the requested JSON."
            ),
            config=config,
            style="translate",
        )
    finally:
        ai_language.reset_output_language(token)
    translated_title, got = _parse(text, title, blocks)
    got = _valid_translations(got, blocks)
    _cache_put(key, target, source_language, {
        "title": translated_title,
        "blocks": got,
        "model": config.model,
    })
    return {"title": translated_title, "blocks": got, "cached": False, "model": config.model}


def _batches(blocks):
    batch = []
    chars = 0
    for block in blocks:
        size = len(block.get("text") or "")
        if batch and (chars + size > MAX_BATCH_CHARS or len(batch) >= MAX_BATCH_BLOCKS):
            yield batch
            batch, chars = [], 0
        batch.append(block)
        chars += size
    if batch:
        yield batch


def _claim(job_id, owner):
    now = timezone.now()
    from django.db.models import Q

    claimable = Q(status=TranslationJob.STATUS_PENDING) | Q(
        status=TranslationJob.STATUS_RUNNING,
        lease_expires_at__lt=now,
    )
    return TranslationJob.objects.filter(pk=job_id, cancel_requested=False).filter(claimable).update(
        status=TranslationJob.STATUS_RUNNING,
        started_at=now,
        lease_owner=owner,
        lease_expires_at=now + datetime.timedelta(seconds=LEASE_SECONDS),
        error="",
    )


def _owner():
    import os
    import socket
    import uuid

    return "%s:%s:%s" % (socket.gethostname(), os.getpid(), uuid.uuid4().hex[:10])


def _renew(job_id, owner):
    return TranslationJob.objects.filter(
        pk=job_id, lease_owner=owner, status=TranslationJob.STATUS_RUNNING, cancel_requested=False
    ).update(lease_expires_at=timezone.now() + datetime.timedelta(seconds=LEASE_SECONDS))


def _update_result(job, owner, result, translated, failed, model_name="", error=""):
    TranslationJob.objects.filter(pk=job.pk, lease_owner=owner, status=TranslationJob.STATUS_RUNNING).update(
        result=result,
        translated_blocks=translated,
        failed_blocks=failed,
        model_name=model_name or job.model_name,
        error=error[:255],
        lease_expires_at=timezone.now() + datetime.timedelta(seconds=LEASE_SECONDS),
    )


def _finalize(job, owner, result, translated, failed, total, error=""):
    if translated >= total and failed == 0:
        status = TranslationJob.STATUS_DONE
    elif translated > 0:
        status = TranslationJob.STATUS_PARTIAL
    else:
        status = TranslationJob.STATUS_ERROR
    result["completeness"] = {
        "complete": status == TranslationJob.STATUS_DONE,
        "status": status,
        "translated": translated,
        "failed": failed,
        "total": total,
        "coverage": round(float(translated) / total, 4) if total else 0.0,
    }
    TranslationJob.objects.filter(pk=job.pk, lease_owner=owner, status=TranslationJob.STATUS_RUNNING).update(
        status=status,
        result=result,
        translated_blocks=translated,
        failed_blocks=failed,
        error=(error or "")[:255],
        finished_at=timezone.now(),
        lease_owner="",
        lease_expires_at=None,
    )
    return status


def _fail_job(job, owner, reason):
    """Fail a claimed job without touching a finished result."""
    now = timezone.now()
    result = job.result if isinstance(job.result, dict) else {}
    completeness = dict(result.get("completeness") or {})
    completeness.update({"complete": False, "status": TranslationJob.STATUS_ERROR})
    result["completeness"] = completeness
    return TranslationJob.objects.filter(
        pk=job.pk, lease_owner=owner, status=TranslationJob.STATUS_RUNNING
    ).update(
        status=TranslationJob.STATUS_ERROR,
        result=result,
        error=(reason or "translation failed")[:255],
        finished_at=now,
        lease_owner="",
        lease_expires_at=None,
    )


def run_job(job_id):
    """Translate one job in bounded batches; safe to redeliver."""
    job = TranslationJob.objects.filter(pk=job_id).first()
    if job is None:
        return "missing"
    if job.status in (TranslationJob.STATUS_DONE, TranslationJob.STATUS_ERROR, TranslationJob.STATUS_CANCELLED):
        return "already %s" % job.status
    owner = _owner()
    if not _claim(job.pk, owner):
        return "already running"
    job.refresh_from_db()
    binding_ok, binding_error = job_binding(job)
    if not binding_ok:
        _fail_job(job, owner, binding_error)
        return "error"
    user = get_user_model().objects.filter(pk=job.user_id, is_active=True).first()
    story = None
    if user is not None:
        story, _found = MStory.find_story(story_hash=job.story_hash)
    if user is None or story is None or not _can_read(user, story):
        _fail_job(job, owner, "translation job story is not readable by its owner")
        return "error"
    if job.source_version != source_version(story, job.target_language):
        _fail_job(job, owner, "translation job source changed")
        return "error"
    token = ai_language.set_output_language(job.target_language)
    attempt_token = ai_summary.set_attempt_job("translation:%s" % job.pk)
    category_token = ai_budget.set_category("manual")
    try:
        result = job.result or {}
        blocks = result.get("blocks") or []
        title = result.get("source_title") or ""
        source_language = result.get("source_language") or ""
        translatable = [block for block in blocks if block.get("type") != "code"]
        total = len(translatable)
        translated = sum(1 for block in translatable if block.get("translated_text"))
        failed = 0
        model_name = ""
        last_error = ""
        for block in blocks:
            if block.get("type") == "code":
                block["translated_text"] = block.get("text") or ""
        for batch in _batches([block for block in translatable if not block.get("translated_text")]):
            if TranslationJob.objects.filter(pk=job.pk, cancel_requested=True).exists():
                raise TranslationCancelled()
            if not _renew(job.pk, owner):
                raise TranslationCancelled()
            try:
                data = _run_batch(title, batch, job.target_language, source_language, refresh=False)
            except Exception as exc:  # noqa: BLE001 - one failed batch must not erase the rest
                last_error = getattr(exc, "message", str(exc)) or "translation failed"
                failed += len(batch)
                _update_result(job, owner, result, translated, failed, model_name, last_error)
                if isinstance(exc, ai_summary.AISummaryError) and exc.code in (429, 503):
                    break
                continue
            model_name = data.get("model") or model_name
            if data.get("title"):
                result["title"] = data["title"]
            got = data.get("blocks") or {}
            for block in batch:
                value = got.get(block["id"])
                if value:
                    block["translated_text"] = value
                    translated += 1
                else:
                    failed += 1
            _update_result(job, owner, result, translated, failed, model_name, last_error)
        result["title"] = result.get("title") or result.get("source_title") or title
        result["blocks"] = blocks
        status = _finalize(job, owner, result, translated, failed, total, last_error)
        return status
    except TranslationCancelled:
        TranslationJob.objects.filter(pk=job.pk, lease_owner=owner).update(
            status=TranslationJob.STATUS_CANCELLED,
            finished_at=timezone.now(),
            lease_owner="",
            lease_expires_at=None,
        )
        return "cancelled"
    except Exception as exc:  # noqa: BLE001 - persist partial work, never a fake success
        logger.exception("translation job failed")
        TranslationJob.objects.filter(pk=job.pk, lease_owner=owner).update(
            status=TranslationJob.STATUS_ERROR,
            error=(getattr(exc, "message", str(exc)) or "translation failed")[:255],
            finished_at=timezone.now(),
            lease_owner="",
            lease_expires_at=None,
        )
        return "error"
    finally:
        ai_budget.reset_category(category_token)
        ai_summary.reset_attempt_job(attempt_token)
        ai_language.reset_output_language(token)


def prepare(story, target):
    title = (story.story_title or "").strip()
    _body, quality = ai_content.readable_body(story)
    if quality != ai_content.OK:
        raise ai_summary.AISummaryError(-1, ai_content.no_content_message(quality))
    blocks = ai_blocks.parse_blocks(story)
    if not blocks:
        raise ai_summary.AISummaryError(-1, ai_content.no_content_message(ai_content.NO_CONTENT))
    source_language = ai_language.guess_language(title + " " + " ".join(block.get("text") or "" for block in blocks[:4])) or "unknown"
    return title, blocks, source_language


def _initial_result(title, blocks, source_language, target, story_hash="", version=""):
    return {
        "story_hash": story_hash,
        "source_version": version,
        "source_title": title,
        "title": "",
        "source_language": source_language,
        "target_language": target,
        "blocks": [
            {**block, "translated_text": (block.get("text") or "") if block.get("type") == "code" else ""}
            for block in blocks
        ],
        "model": "",
        "completeness": {"complete": False, "status": "pending", "translated": 0, "failed": 0,
                         "total": len([b for b in blocks if b.get("type") != "code"]), "coverage": 0.0},
    }


def start_job(user, story, target_language=None, refresh=False):
    target = ai_language.normalize(target_language) or ai_language.current()
    if not _can_read(user, story):
        raise ai_summary.AISummaryError(-1, "that story is not in your subscriptions")
    title, blocks, source_language = prepare(story, target)
    version = source_version(story, target)
    from django.contrib.auth import get_user_model

    with transaction.atomic():
        # Serialize job creation per owner so two tabs / concurrent requests
        # create one logical job for the same story, target and fingerprint.
        locked = get_user_model().objects.select_for_update().filter(pk=user.pk).first()
        if locked is None:
            raise ai_summary.AISummaryError(-1, "that story is not in your subscriptions")
        active = TranslationJob.objects.filter(
            user=user, story_hash=story.story_hash, target_language=target,
            status__in=(TranslationJob.STATUS_PENDING, TranslationJob.STATUS_RUNNING),
        ).first()
        if active is not None:
            return active, False
        if not refresh:
            previous = TranslationJob.objects.filter(
                user=user, story_hash=story.story_hash, target_language=target,
                source_version=version, status__in=(TranslationJob.STATUS_DONE, TranslationJob.STATUS_PARTIAL),
            ).first()
            if previous is not None:
                return previous, True
        result = _initial_result(title, blocks, source_language, target, story.story_hash, version)
        job = TranslationJob.objects.create(
            user=user, story_hash=story.story_hash, target_language=target,
            source_language=source_language, source_version=version,
            status=TranslationJob.STATUS_PENDING, result=result,
            total_blocks=result["completeness"]["total"],
        )
    chars = sum(len(block.get("text") or "") for block in blocks if block.get("type") != "code")
    if chars <= SYNC_CHARS and len(blocks) <= SYNC_BLOCKS:
        run_job(job.pk)
        job.refresh_from_db()
        return job, False
    from apps.reader.tasks import TaskAITranslation

    TaskAITranslation.delay(job.pk)
    return job, False


def retry_job(job):
    binding_ok, _reason = job_binding(job)
    if not binding_ok:
        return job
    if job.status not in (TranslationJob.STATUS_PARTIAL, TranslationJob.STATUS_ERROR):
        return job
    user = get_user_model().objects.filter(pk=job.user_id, is_active=True).first()
    story = None
    if user is not None:
        story, _found = MStory.find_story(story_hash=job.story_hash)
    if user is None or story is None or not _can_read(user, story):
        return job
    if job.source_version != source_version(story, job.target_language):
        return job
    updated = TranslationJob.objects.filter(
        pk=job.pk, user_id=job.user_id,
        status__in=(TranslationJob.STATUS_PARTIAL, TranslationJob.STATUS_ERROR),
    ).update(
        status=TranslationJob.STATUS_PENDING,
        cancel_requested=False,
        error="",
        finished_at=None,
        lease_owner="",
        lease_expires_at=None,
    )
    if not updated:
        return job
    job.refresh_from_db()
    from apps.reader.tasks import TaskAITranslation

    TaskAITranslation.delay(job.pk)
    return job


def cancel_job(job):
    if job is None or not job.pk or not job.user_id:
        return job
    if job.status == TranslationJob.STATUS_PENDING:
        TranslationJob.objects.filter(pk=job.pk, user_id=job.user_id).update(
            status=TranslationJob.STATUS_CANCELLED,
            cancel_requested=True,
            finished_at=timezone.now(),
        )
    else:
        TranslationJob.objects.filter(pk=job.pk, user_id=job.user_id).update(cancel_requested=True)
    return job
