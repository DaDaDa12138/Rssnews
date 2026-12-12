"""AI summaries for a single story.

The reader asks for one story at a time and the result is cached per story hash, so
this endpoint stays thin: validate, find the story, hand it to apps.reader.ai_summary.
"""

import json as jsonlib

from django.conf import settings
from django.core.cache import cache
from django.utils.translation import gettext as _

from ._base import *  # noqa: F401,F403

from apps.reader import ai_language, ai_summary
from apps.reader.models import StorySummary


@ajax_login_required
@json.json_view
def ai_summarize(request):
    if request.method != "POST":
        return dict(code=-1, message="summarize takes a POST")

    if not ai_summary.is_configured():
        return dict(code=-1, message="AI summaries are not configured")

    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return dict(code=-1, message="malformed request body")
    if not isinstance(payload, dict):
        return dict(code=-1, message="malformed request body")

    story_hash = payload.get("story_hash")
    if not isinstance(story_hash, str) or not story_hash:
        return dict(code=-1, message="story_hash is required")

    style = payload.get("style") if isinstance(payload.get("style"), str) else "brief"
    if style not in ai_summary.MAX_STYLES:
        style = "brief"
    # Do not rebind gettext to "_" here: the error branch below calls _(message).
    story, _found = MStory.find_story(story_hash=story_hash)
    if not story:
        return dict(code=-1, message="that story is not available any more")

    # A story hash is guessable, and every miss costs an upstream call. Only
    # summarise stories the reader can actually see: still subscribed, or kept as
    # a starred story after unsubscribing. apps/reader/views/ai.py
    subscribed = UserSubscription.objects.filter(
        user=request.user, feed_id=story.story_feed_id
    ).exists()
    starred = MStarredStory.objects.filter(
        user_id=request.user.pk, story_hash=story_hash
    ).exists()
    if not (subscribed or starred):
        return dict(code=-1, message="that story is not in your subscriptions")

    # Per-user cooldown, mirroring the digest one. Cache hits stay free and instant;
    # only a request that is about to call the model is throttled.
    needs_call = bool(payload.get("refresh")) or not StorySummary.objects.filter(
        story_hash=story_hash, style=style
    ).exists()
    cooldown = getattr(settings, "AI_SUMMARIZE_COOLDOWN_SECONDS", 2)
    if needs_call and cooldown:
        cooldown_key = "ai-summarize-cooldown:%s" % request.user.pk
        if not cache.add(cooldown_key, 1, cooldown):
            return dict(code=-1, message="one summary at a time, try again shortly")

    language_token = ai_language.set_output_language(
        ai_language.resolve(request, explicit=payload.get("language"))
    )
    try:
        summary = ai_summary.summarize_story(
            story, style=style, refresh=bool(payload.get("refresh"))
        )
    except ai_summary.AISummaryError as error:
        return dict(code=error.code, message=_(error.message))
    finally:
        ai_language.reset_output_language(language_token)

    return dict(
        code=1,
        summary=summary,
        model=ai_summary.get_config().model,
        style=style,
        story_hash=story_hash,
        output_language=ai_language.resolve(request, explicit=payload.get("language")),
    )


@ajax_login_required
@json.json_view
def ai_brief(request):
    """A short briefing over the unread stories of one scope (river, feed, folder)."""
    if request.method != "POST":
        return dict(code=-1, message="brief takes a POST")

    if not ai_summary.is_configured():
        return dict(code=-1, message="AI summaries are not configured")

    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return dict(code=-1, message="malformed request body")
    if not isinstance(payload, dict):
        return dict(code=-1, message="malformed request body")

    scope = payload.get("scope") if isinstance(payload.get("scope"), str) else "river:"
    limit = payload.get("limit") if isinstance(payload.get("limit"), int) else 25
    limit = max(5, min(limit, 50))

    import redis
    from django.conf import settings as django_settings

    from apps.reader.models import UserSubscription

    feed_ids = list(
        UserSubscription.objects.filter(user_id=request.user.pk, active=True)
        .values_list("feed_id", flat=True)
    )
    if not feed_ids:
        return dict(code=-1, message="there is nothing unread to brief")

    # Read state lives in the RS:<user> set, not on the story row, so the newest
    # candidates are fetched first and then filtered against it.
    candidates = list(
        MStory.objects(story_feed_id__in=feed_ids).order_by("-story_date")[: limit * 4]
    )
    reader = redis.Redis(connection_pool=django_settings.REDIS_STORY_HASH_POOL)
    read_key = "RS:%s" % request.user.pk
    stories = [story for story in candidates if not reader.sismember(read_key, story.story_hash)][:limit]
    if not stories:
        return dict(code=-1, message="there is nothing unread to brief")

    language_token = ai_language.set_output_language(
        ai_language.resolve(request, explicit=payload.get("language"))
    )
    try:
        brief = ai_summary.summarize_brief(stories, f"{request.user.pk}:{scope}", refresh=bool(payload.get("refresh")))
    except ai_summary.AISummaryError as error:
        return dict(code=error.code, message=_(error.message))
    finally:
        ai_language.reset_output_language(language_token)

    return dict(code=1, brief=brief, count=len(stories), model=ai_summary.get_config().model, output_language=ai_language.resolve(request, explicit=payload.get("language")))
