"""Feed health: which subscriptions stopped delivering.

Every reader eventually accumulates feeds that answer 200 with an empty body, feeds
that time out, and feeds whose site moved. Nothing in the normal UI shows that, so a
dead feed just sits in the sidebar looking fine. This endpoint ranks the worst
offenders by consecutive errors and by time since the last story, which is the pair
that actually distinguishes "quiet site" from "broken fetch".
"""

from datetime import timedelta

from ._base import *  # noqa: F401,F403

from apps.reader.models import UserSubscription
from apps.rss_feeds.models import Feed


@ajax_login_required
@json.json_view
def feed_health(request):
    if request.method != "GET":
        return dict(code=-1, message="feed health takes a GET")

    user = request.user
    now = datetime.datetime.utcnow()
    stale_after = now - timedelta(days=30)

    # Only this reader's subscriptions: Feed.objects.filter(active=True) also holds
    # feeds that other accounts subscribe to, which made the count disagree with the
    # sidebar.
    feed_ids = list(
        UserSubscription.objects.filter(user=user, active=True).values_list("feed_id", flat=True)
    )
    feeds = Feed.objects.filter(pk__in=feed_ids).only(
        "feed_title", "feed_address", "last_update", "last_story_date",
        "errors_since_good", "min_to_decay", "average_stories_per_month",
    )

    rows = []
    for feed in feeds:
        last_story = feed.last_story_date
        days_since_story = (now - last_story).days if last_story else None
        rows.append({
            "feed_id": feed.pk,
            "feed_title": feed.feed_title,
            "feed_address": feed.feed_address,
            "errors_since_good": feed.errors_since_good or 0,
            "days_since_story": days_since_story,
            "days_since_update": (now - feed.last_update).days if feed.last_update else None,
            "stories_per_month": feed.average_stories_per_month or 0,
            "stale": bool(last_story and last_story < stale_after),
        })

    broken = sorted(
        [row for row in rows if row["errors_since_good"] > 0 or row["days_since_story"] is None
         or (row["days_since_story"] or 0) > 60],
        key=lambda row: (-row["errors_since_good"], -(row["days_since_story"] or 9999)),
    )

    return dict(
        code=1,
        total=len(rows),
        broken=broken[:50],
        stale_count=sum(1 for row in rows if row["stale"]),
        error_count=sum(1 for row in rows if row["errors_since_good"] > 0),
    )
