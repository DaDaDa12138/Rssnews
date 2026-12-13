"""Translate story titles and paragraphs on demand.

The reader translates a batch of plain strings and keeps the result in memory, so this
endpoint is deliberately dumb: check the shape, hand the strings to
apps.reader.translation, and return one entry per input in the same order. Errors travel
in the body's code field, the way every other reader endpoint reports them.
"""

import json as jsonlib

from django.utils.translation import gettext as _

from ._base import *  # noqa: F401,F403

from apps.reader import ai_language, ai_summary, ai_translate, translation
from apps.reader.models import TranslationJob


@ajax_login_required
@json.json_view
def translate_text(request):
    if request.method != "POST":
        return dict(code=-1, message="translate takes a POST")

    if not getattr(settings, "TRANSLATE_ENABLED", False):
        return dict(code=-1, message="translation is disabled")

    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return dict(code=-1, message="malformed request body")
    if not isinstance(payload, dict):
        return dict(code=-1, message="malformed request body")

    texts = payload.get("texts")
    if not isinstance(texts, list) or not texts:
        return dict(code=-1, message="texts must be a non-empty list")
    if len(texts) > settings.TRANSLATE_MAX_TEXTS:
        return dict(code=-1, message=f"at most {settings.TRANSLATE_MAX_TEXTS} texts per request")
    if not all(isinstance(text, str) for text in texts):
        return dict(code=-1, message="texts must be strings")
    if sum(len(text) for text in texts) > settings.TRANSLATE_MAX_REQUEST_CHARS:
        return dict(code=-1, message="request is too large")

    try:
        result = translation.translate_texts(texts, payload.get("target_lang"))
    except translation.TranslationError as error:
        return dict(code=error.code, message=error.message)

    return dict(code=0, **result)


def _can_read(user, story):
    if UserSubscription.objects.filter(user=user, feed_id=story.story_feed_id).exists():
        return True
    return MStarredStory.objects.filter(user_id=user.pk, story_hash=story.story_hash).exists()


@ajax_login_required
@json.json_view
def translate_article(request):
    """Start one article translation job.

    Short articles complete inside this request; long articles return a job id and
    the browser polls ``translation_job``.  The original HTML is never touched by
    the server, so a failed/partial job cannot destroy the reader's article.
    """
    if request.method != "POST":
        return dict(code=-1, message="translation takes a POST")
    if not ai_summary.is_configured():
        return dict(code=-1, message="AI translation is not configured")
    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return dict(code=-1, message="malformed request body")
    if not isinstance(payload, dict):
        return dict(code=-1, message="malformed request body")
    story_hash = payload.get("story_hash")
    if not isinstance(story_hash, str) or not story_hash:
        return dict(code=-1, message="story_hash is required")

    story, _found = MStory.find_story(story_hash=story_hash)
    if not story:
        return dict(code=-1, message="that story is not available any more")
    if not _can_read(request.user, story):
        return dict(code=-1, message="that story is not in your subscriptions")

    target = ai_language.resolve(request, explicit=payload.get("target_language"))
    try:
        job, cached = ai_translate.start_job(
            request.user, story, target_language=target, refresh=bool(payload.get("refresh"))
        )
    except ai_summary.AISummaryError as error:
        return dict(code=error.code, message=_(error.message))
    return dict(code=1, job=job.summary_dict(), job_id=job.pk, cached=cached)


@ajax_login_required
@json.json_view
def translation_job(request, job_id):
    """Return one owner-scoped translation job; polling never calls the model."""
    job = TranslationJob.objects.filter(pk=job_id, user=request.user).first()
    if job is None:
        return dict(code=-1, message="translation job not found")
    return dict(code=1, job=job.summary_dict())


@ajax_login_required
@json.json_view
def translation_retry(request, job_id):
    if request.method != "POST":
        return dict(code=-1, message="retry takes a POST")
    job = TranslationJob.objects.filter(pk=job_id, user=request.user).first()
    if job is None:
        return dict(code=-1, message="translation job not found")
    ai_translate.retry_job(job)
    job.refresh_from_db()
    return dict(code=1, job=job.summary_dict())


@ajax_login_required
@json.json_view
def translation_cancel(request, job_id):
    if request.method != "POST":
        return dict(code=-1, message="cancel takes a POST")
    job = TranslationJob.objects.filter(pk=job_id, user=request.user).first()
    if job is None:
        return dict(code=-1, message="translation job not found")
    ai_translate.cancel_job(job)
    job.refresh_from_db()
    return dict(code=1, job=job.summary_dict())
