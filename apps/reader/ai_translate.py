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
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.reader import ai_blocks, ai_budget, ai_content, ai_language, ai_inputs, ai_summary
from apps.reader.models import TranslationCache, TranslationJob

logger = logging.getLogger(__name__)

TRANSLATION_VERSION = "r14-2026-12-13"
PROMPT_VERSION = "r14-blocks-1"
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
    payload = [{"id": block["id"], "type": block["type"], "text": block.get("text") or ""} for block in blocks]
    return (
        "Translate this news article into %s (%s). Return ONLY valid JSON with this shape: "
        '{"title": "translated title", "blocks": [{"id": "b1", "text": "translated text"}]}. '
        "Translate every block; keep the same ids, order and count. Do not merge, split, omit, "
        "summarize or add facts. Preserve names, numbers, units, code, URLs and direct quotations. "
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
            return {
                "title": cached.get("title") or "",
                "blocks": cached.get("blocks") or {},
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


def _initial_result(title, blocks, source_language, target):
    return {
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
    title, blocks, source_language = prepare(story, target)
    version = source_version(story, target)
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
    result = _initial_result(title, blocks, source_language, target)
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
    if job.status not in (TranslationJob.STATUS_PARTIAL, TranslationJob.STATUS_ERROR):
        return job
    TranslationJob.objects.filter(pk=job.pk).update(
        status=TranslationJob.STATUS_PENDING,
        cancel_requested=False,
        error="",
        finished_at=None,
        lease_owner="",
        lease_expires_at=None,
    )
    job.refresh_from_db()
    from apps.reader.tasks import TaskAITranslation

    TaskAITranslation.delay(job.pk)
    return job


def cancel_job(job):
    if job.status == TranslationJob.STATUS_PENDING:
        TranslationJob.objects.filter(pk=job.pk).update(
            status=TranslationJob.STATUS_CANCELLED,
            cancel_requested=True,
            finished_at=timezone.now(),
        )
    else:
        TranslationJob.objects.filter(pk=job.pk).update(cancel_requested=True)
    return job
