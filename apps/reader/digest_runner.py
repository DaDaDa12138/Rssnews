"""Background execution for digests too large to build inside one request.

The digest reads every story in the window, and a week of a few dozen feeds can be
thousands of stories. The request path only handles small windows; everything else
lands here, where the work can take minutes without hitting the web timeout.
"""

import logging

logger = logging.getLogger(__name__)


def run_digest(digest_id):
    from apps.reader import ai_summary
    from apps.reader.models import AIDigest
    from apps.reader.views.ai_digest import _window_label, collect_groups, finish_digest

    digest = AIDigest.objects.filter(pk=digest_id).first()
    if digest is None:
        return "missing"
    if digest.status not in ("pending", "running"):
        return "already %s" % digest.status

    AIDigest.objects.filter(pk=digest.pk).update(status="running", error="")
    options = digest.options or {}

    try:
        groups = collect_groups(digest.user_id, digest.feed_ids, digest.since, digest.until, options)
        if not groups:
            AIDigest.objects.filter(pk=digest.pk).update(status="error", error="no stories in that window")
            return "empty"

        total = sum(len(group["stories"]) for group in groups)
        AIDigest.objects.filter(pk=digest.pk).update(story_count=total)

        def progress(done, total_batches):
            AIDigest.objects.filter(pk=digest.pk).update(
                progress_done=done, progress_total=total_batches
            )

        key = "%s:%s" % (
            digest.user_id,
            ai_summary.digest_key(digest.feed_ids, digest.window_hours, None, None, options),
        )
        finish_digest(
            digest,
            groups,
            _window_label(digest.window_hours),
            key,
            refresh=True,
            progress=progress,
        )
        return "done"
    except ai_summary.AISummaryError as error:
        AIDigest.objects.filter(pk=digest.pk).update(status="error", error=error.message[:250])
        return "error: %s" % error.message
    except Exception as error:  # noqa: BLE001 - the page must see a reason, not a 500
        logger.exception("digest %s failed", digest_id)
        AIDigest.objects.filter(pk=digest.pk).update(status="error", error=str(error)[:250])
        return "error: %s" % error
