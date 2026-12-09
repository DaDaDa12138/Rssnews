"""Standing rules over incoming stories.

A rule is a predicate plus one action. The periodic task walks each active rule,
looks at the stories that arrived since the last run, and applies the action for
that rule's owner. Nothing here touches another user's read state: every write is
keyed by the rule's own user.
"""

import datetime
import logging

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from apps.reader.models import FeedRule, RUserStory
from apps.rss_feeds.models import MStory

# How far back a run looks. Wide enough to cover a feed that was slow to fetch,
# narrow enough that a rule added today does not rewrite last week.
RULE_WINDOW_HOURS = getattr(settings, "RULE_WINDOW_HOURS", 48)
# A single run never touches more stories than this per rule; the next run picks
# up where this one stopped because the window keeps moving forward.
RULE_BATCH_SIZE = getattr(settings, "RULE_BATCH_SIZE", 200)


def active_rules(user=None):
    query = FeedRule.objects.filter(active=True)
    if user is not None:
        query = query.filter(user=user)
    return query.select_related("user")


def candidate_stories(rule, since):
    query = MStory.objects(story_date__gte=since).order_by("-story_date")
    if rule.feed_id:
        query = query.filter(story_feed_id=rule.feed_id)
    return query[:RULE_BATCH_SIZE]


def apply_action(rule, story):
    """Apply one rule to one story. Returns True when something changed."""
    if rule.action in ("mark_read", "hide"):
        RUserStory.mark_read(rule.user_id, story.story_feed_id, story.story_hash)
        return True

    if rule.action == "tag":
        tag = (rule.action_value or "").strip()
        if not tag:
            return False
        tags = list(story.story_tags or [])
        if tag in tags:
            return False
        tags.append(tag)
        MStory.objects(story_hash=story.story_hash).update(story_tags=tags)
        return True

    return False


def apply_rules(user=None, now=None):
    """Run every active rule once. Returns a per-rule count of matched stories."""
    now = now or timezone.now()
    since = now - datetime.timedelta(hours=RULE_WINDOW_HOURS)
    results = {}

    for rule in active_rules(user=user):
        matched = 0
        for story in candidate_stories(rule, since):
            if not rule.matches(story):
                continue
            if apply_action(rule, story):
                matched += 1
        if matched:
            FeedRule.objects.filter(pk=rule.pk).update(last_matched_at=now)
        results[rule.pk] = matched

    total = sum(results.values())
    if total:
        logging.debug(" ---> ~FYRules matched ~SB%s~SN stories across ~SB%s~SN rules" % (total, len(results)))
    return results
