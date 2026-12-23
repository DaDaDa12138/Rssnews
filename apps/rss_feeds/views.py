"""RSS feed views: feed CRUD, story detail, feed statistics, and exception handling.

API endpoints for adding/removing/moving feeds, loading individual stories,
fetching original page content, viewing feed statistics, and managing feed
exceptions (address changes, duplicate detection).
"""

import base64
import datetime
import hashlib
import io
import ipaddress
import re
import socket
import time
import zlib
from urllib.parse import urljoin, urlparse

import redis
import requests
import urllib3
from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from PIL import Image, UnidentifiedImageError
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.http import Http404, HttpResponse, HttpResponseForbidden, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils.translation import gettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import condition, require_POST

from apps.analyzer.models import get_classifiers_for_user
from apps.reader.models import UserSubscription
from apps.rss_feeds import feed_diagnostics, fulltext_cache
from apps.rss_feeds.models import (
    DIRECT_ROUTE,
    Feed,
    MFeedIcon,
    MFetchHistory,
    MStarredStory,
    MStory,
    NetworkRouteProfile,
    extract_media_urls_from_html,
    invalidate_route_cache,
    normalize_media_html,
)
from utils import json_functions as json
from utils import log as logging
from utils.feed_functions import relative_timesince, relative_timeuntil
from utils.ratelimit import ratelimit
from utils.story_functions import sanitize_story_html
from utils.url_safety import (
    BLOCKED_PRIVATE_URL_MESSAGE,
    ProxyRouteError,
    ResponseTooLargeError,
    UnsafeUrlError,
    safe_requests_request,
    validate_public_url,
)
from utils.user_functions import ajax_login_required, get_user
from utils.view_functions import get_argument_or_404, int_argument, is_true, required_params

# Address fragments that never make sense in feed autocomplete results.
IGNORE_AUTOCOMPLETE = (
    "facebook.com/feeds/notifications.php",
    "inbox",
    "secret",
    "password",
    "latitude",
)


def normalize_feed_id(feed_id):
    """Clients sometimes send the DOM element id ('feed:123') instead of the bare feed id."""
    if not feed_id:
        return None

    feed_id = str(feed_id)
    if feed_id.startswith("feed:"):
        feed_id = feed_id[len("feed:") :]
    if not feed_id.isdigit():
        return None

    return int(feed_id)


@json.json_view
def load_single_feed(request, feed_id):
    user = get_user(request)
    feed = get_object_or_404(Feed, pk=feed_id)
    classifiers = get_classifiers_for_user(user, feed_id=feed.pk)

    payload = feed.canonical(full=True)
    payload["classifiers"] = classifiers

    return payload


def feed_favicon_etag(request, feed_id):
    try:
        feed_icon = MFeedIcon.objects.get(feed_id=feed_id)
    except MFeedIcon.DoesNotExist:
        return

    etag_source = "%s:%s:%s:%s" % (
        feed_icon.color or "",
        feed_icon.icon_url or "",
        feed_icon.not_found or False,
        feed_icon.data or "",
    )
    return hashlib.md5(etag_source.encode("utf-8")).hexdigest()


@condition(etag_func=feed_favicon_etag)
def load_feed_favicon(request, feed_id):
    not_found = False
    try:
        feed_icon = MFeedIcon.objects.get(feed_id=feed_id)
    except MFeedIcon.DoesNotExist:
        logging.user(request, "~FBNo feed icon found: %s" % feed_id)
        not_found = True

    if not_found or not feed_icon.data:
        return HttpResponseRedirect(settings.MEDIA_URL + "img/icons/nouns/world.svg")

    icon_data = base64.b64decode(feed_icon.data)
    return HttpResponse(icon_data, content_type="image/png")


@json.json_view
def feed_autocomplete(request):
    query = request.GET.get("term") or request.GET.get("query")
    version = int_argument(request.GET, "v", 1)
    autocomplete_format = request.GET.get("format", "autocomplete")
    limit = int_argument(request.GET, "limit", 5)

    if not query:
        return dict(code=-1, message=gettext("Specify a search 'term'."), feeds=[], term=query)

    if "." in query:
        try:
            parts = urlparse(query)
            if not parts.hostname and not re.match(r"https?://", query):
                parts = urlparse("http://%s" % re.sub(r"^https?:", "", query))
            if parts.hostname:
                query = [parts.hostname]
                query.extend([p for p in parts.path.split("/") if p])
                query = " ".join(query)
        except:
            logging.user(request, "~FGAdd search, could not parse url in ~FR%s" % query)

    query_params = query.split(" ")
    tries_left = 5
    while len(query_params) and tries_left:
        tries_left -= 1
        feed_ids = Feed.autocomplete(" ".join(query_params), limit=limit)
        if feed_ids:
            break
        else:
            query_params = query_params[:-1]

    feeds = list(set([Feed.get_by_id(feed_id) for feed_id in feed_ids]))
    feeds = [feed for feed in feeds if feed and not feed.branch_from_feed]
    feeds = [feed for feed in feeds if all([x not in feed.feed_address for x in IGNORE_AUTOCOMPLETE])]

    if autocomplete_format == "autocomplete":
        feeds = [
            {
                "id": feed.pk,
                "value": feed.feed_address,
                "label": feed.feed_title,
                "tagline": feed.data and feed.data.feed_tagline,
                "num_subscribers": feed.num_subscribers,
            }
            for feed in feeds
        ]
    else:
        feeds = [feed.canonical(full=True) for feed in feeds]
    feeds = sorted(feeds, key=lambda f: -1 * f["num_subscribers"])

    feed_ids = [f["id"] for f in feeds]
    feed_icons = dict((icon.feed_id, icon) for icon in MFeedIcon.objects.filter(feed_id__in=feed_ids))

    for feed in feeds:
        if feed["id"] in feed_icons:
            feed_icon = feed_icons[feed["id"]]
            if feed_icon.data:
                feed["favicon_color"] = feed_icon.color
                feed["favicon"] = feed_icon.data

    logging.user(
        request,
        "~FGAdd Search: ~SB%s ~SN(%s matches)"
        % (
            query,
            len(feeds),
        ),
    )

    if version > 1:
        return {
            "feeds": feeds,
            "term": query,
        }
    else:
        return feeds


@ratelimit(minutes=1, requests=30)
@json.json_view
@ajax_login_required
def load_feed_statistics(request, feed_id):
    user = get_user(request)
    feed = get_object_or_404(Feed, pk=feed_id)
    stats = assemble_statistics(user, feed_id)

    logging.user(request, "~FBStatistics: ~SB%s" % (feed))

    return stats


@ajax_login_required
def load_feed_statistics_embedded(request, feed_id):
    user = get_user(request)
    feed = get_object_or_404(Feed, pk=feed_id)
    stats = assemble_statistics(user, feed_id)

    logging.user(request, "~FBStatistics (~FCembedded~FB): ~SB%s" % (feed))

    return render(
        request,
        "rss_feeds/statistics.xhtml",
        {
            "stats": stats,
            "feed_json": feed.canonical(),
            "feed": feed,
        },
    )


def assemble_statistics(user, feed_id):
    user_timezone = user.profile.timezone
    stats = dict()
    feed = get_object_or_404(Feed, pk=feed_id)
    feed.update_all_statistics()
    feed.set_next_scheduled_update(verbose=True, skip_scheduling=True)
    feed.save_feed_story_history_statistics()
    feed.save_classifier_counts()

    # Dates of last and next update
    stats["active"] = feed.active
    stats["last_update"] = relative_timesince(feed.last_update)
    stats["next_update"] = relative_timeuntil(feed.next_scheduled_update)
    stats["push"] = feed.is_push
    stats["fs_size_bytes"] = feed.fs_size_bytes
    stats["archive_count"] = feed.archive_count

    # Minutes between updates
    update_interval_minutes = feed.get_next_scheduled_update(force=True, verbose=False)
    stats["update_interval_minutes"] = update_interval_minutes
    original_active_premium_subscribers = feed.active_premium_subscribers
    original_premium_subscribers = feed.premium_subscribers
    feed.active_premium_subscribers = max(feed.active_premium_subscribers + 1, 1)
    feed.premium_subscribers += 1
    premium_update_interval_minutes = feed.get_next_scheduled_update(
        force=True, verbose=False, premium_speed=True
    )
    feed.active_premium_subscribers = original_active_premium_subscribers
    feed.premium_subscribers = original_premium_subscribers
    stats["premium_update_interval_minutes"] = premium_update_interval_minutes
    stats["errors_since_good"] = feed.errors_since_good

    # Stories per month - average and month-by-month breakout
    average_stories_per_month, story_count_history = (
        feed.average_stories_per_month,
        feed.data.story_count_history,
    )
    stats["average_stories_per_month"] = average_stories_per_month
    story_count_history = story_count_history and json.decode(story_count_history)
    if story_count_history and isinstance(story_count_history, dict):
        stats["story_count_history"] = story_count_history["months"]
        stats["story_days_history"] = story_count_history["days"]
        stats["story_hours_history"] = story_count_history["hours"]
    else:
        stats["story_count_history"] = story_count_history

    # Rotate hours to match user's timezone offset
    localoffset = user_timezone.utcoffset(datetime.datetime.utcnow())
    hours_offset = int(localoffset.total_seconds() / 3600)
    rotated_hours = {}
    for hour, value in list(stats["story_hours_history"].items()):
        rotated_hours[str(int(hour) + hours_offset)] = value
    stats["story_hours_history"] = rotated_hours

    # Subscribers
    stats["subscriber_count"] = feed.num_subscribers
    stats["num_subscribers"] = feed.num_subscribers
    stats["stories_last_month"] = feed.stories_last_month
    stats["last_load_time"] = feed.last_load_time
    stats["premium_subscribers"] = feed.premium_subscribers
    stats["active_subscribers"] = feed.active_subscribers
    stats["active_premium_subscribers"] = feed.active_premium_subscribers

    # Classifier counts
    stats["classifier_counts"] = json.decode(feed.data.feed_classifier_counts)

    # Fetch histories
    fetch_history = MFetchHistory.feed(feed_id, timezone=user_timezone)
    stats["feed_fetch_history"] = fetch_history["feed_fetch_history"]
    stats["page_fetch_history"] = fetch_history["page_fetch_history"]
    stats["feed_push_history"] = fetch_history["push_history"]

    return stats


@json.json_view
@ajax_login_required
def load_feed_settings(request, feed_id):
    stats = dict()
    feed = get_object_or_404(Feed, pk=feed_id)
    user = get_user(request)
    timezone = user.profile.timezone

    fetch_history = MFetchHistory.feed(feed_id, timezone=timezone)
    stats["feed_fetch_history"] = fetch_history["feed_fetch_history"]
    stats["page_fetch_history"] = fetch_history["page_fetch_history"]
    stats["feed_push_history"] = fetch_history["push_history"]
    stats["duplicate_addresses"] = feed.duplicate_addresses.all()

    return stats


@ajax_login_required
@require_POST
@json.json_view
def save_feed_fetch_interval(request):
    """Store the reader's fetch interval for one feed and reschedule it.

    An empty fetch_interval puts the feed back on the reader-wide preference.
    """
    feed_id = int(request.POST.get("feed_id") or 0)
    raw_interval = (request.POST.get("fetch_interval") or "").strip()
    interval = None
    if raw_interval and raw_interval != "auto":
        try:
            interval = int(raw_interval)
        except (TypeError, ValueError):
            return dict(code=-1, message=gettext("Invalid fetch interval"))
        if interval < 1 or interval > 60 * 24 * 7:
            return dict(code=-1, message=gettext("Fetch interval out of range"))

    feed = Feed.get_by_id(feed_id)
    if not feed:
        raise Http404

    feed.fetch_interval = interval
    feed.save(update_fields=["fetch_interval"])
    feed.set_next_scheduled_update(verbose=False)
    logging.user(
        request,
        "~FRSetting fetch interval for ~SB%s~SN to %s min"
        % (feed, interval if interval else "the global preference"),
    )

    return dict(
        code=1,
        feed_id=feed.pk,
        fetch_interval=interval,
        next_scheduled_update=feed.next_scheduled_update.strftime("%s"),
    )


@ajax_login_required
@ratelimit(minutes=1, requests=30)
@json.json_view
def exception_retry(request):
    user = get_user(request)
    feed_id = get_argument_or_404(request, "feed_id")
    reset_fetch = json.decode(request.POST["reset_fetch"])
    feed = Feed.get_by_id(feed_id)
    original_feed = feed

    if not feed:
        raise Http404

    feed.schedule_feed_fetch_immediately()
    changed = False
    if feed.has_page_exception:
        changed = True
        feed.has_page_exception = False
    if feed.has_feed_exception:
        changed = True
        feed.has_feed_exception = False
    if not feed.active:
        changed = True
        feed.active = True
    if changed:
        feed.save(update_fields=["has_page_exception", "has_feed_exception", "active"])

    original_fetched_once = feed.fetched_once
    if reset_fetch:
        logging.user(request, "~FRRefreshing exception feed: ~SB%s" % (feed))
        feed.fetched_once = False
    else:
        logging.user(request, "~FRForcing refreshing feed: ~SB%s" % (feed))

        feed.fetched_once = True
    if feed.fetched_once != original_fetched_once:
        feed.save(update_fields=["fetched_once"])

    feed = feed.update(force=True, compute_scores=False, verbose=True)
    feed = Feed.get_by_id(feed.pk)

    try:
        usersub = UserSubscription.objects.get(user=user, feed=feed)
    except UserSubscription.DoesNotExist:
        usersubs = UserSubscription.objects.filter(user=user, feed=original_feed)
        if usersubs:
            usersub = usersubs[0]
            usersub.switch_feed(feed, original_feed)
        else:
            return {"code": -1}
    usersub.calculate_feed_scores(silent=False)

    feeds = {feed.pk: usersub and usersub.canonical(full=True), feed_id: usersub.canonical(full=True)}
    return {"code": 1, "feeds": feeds}


def find_or_create_feed_for_branch(original_feed, feed_address, feed_link):
    """The feed a reader leaving original_feed for this address and link moves onto, whether
    this call created it (only then do the Change Feed Address views make it a branch), and
    whether nothing holds the address at all, in which case the reader stays on
    original_feed. A feed that already holds the address has readers of its own and is never
    re-parented under the reader's feed (forum #13860). Feed.save folds a new row into a feed
    another request created at this address meanwhile and leaves the instance without an id,
    so the id is what says the row is ours (Feed.save handles the IntegrityError itself).
    apps/rss_feeds/views.py
    """
    hash_address_and_link = Feed.generate_hash_address_and_link(feed_address, feed_link)
    try:
        return Feed.objects.get(hash_address_and_link=hash_address_and_link), False, False
    except Feed.DoesNotExist:
        pass
    new_feed = Feed.objects.create(feed_address=feed_address, feed_link=feed_link)
    if new_feed.pk is not None:
        return new_feed, True, False
    existing_feed = Feed.objects.filter(hash_address_and_link=hash_address_and_link).first()
    if existing_feed:
        return existing_feed, False, False
    return original_feed, False, True


@ajax_login_required
@json.json_view
def exception_change_feed_address(request):
    feed_id = normalize_feed_id(request.POST.get("feed_id"))
    if not feed_id:
        return {"code": -1, "message": gettext("Missing or invalid feed id.")}

    feed = get_object_or_404(Feed, pk=feed_id)
    original_feed = feed
    feed_address = request.POST["feed_address"]
    timezone = request.user.profile.timezone
    code = -1

    try:
        validate_public_url(feed_address)
    except UnsafeUrlError:
        return {"code": -1, "message": BLOCKED_PRIVATE_URL_MESSAGE}

    # Branch to the feed at this address, broken or not. The old "fix broken feed"
    # path mutated the reader's current feed instead of moving them onto a working one.
    logging.user(
        request, "~FRBranching feed by address: ~SB%s~SN to ~SB%s" % (feed.feed_address, feed_address)
    )
    feed, created_branch, left_in_place = find_or_create_feed_for_branch(
        original_feed, feed_address, feed.feed_link
    )
    code = -1 if left_in_place else 1
    # Only a feed made here for this reader becomes a branch. A feed that already holds the
    # address has readers of its own: re-parenting it under this one hid it from search and
    # let it lose a merge to this feed, moving all of them (forum #13860). The reader is
    # switched onto it below either way. apps/rss_feeds/views.py
    if created_branch and feed.pk != original_feed.pk:
        try:
            feed.branch_from_feed = original_feed.branch_from_feed or original_feed
        except Feed.DoesNotExist:
            feed.branch_from_feed = original_feed
        feed.feed_address_locked = True
        feed = feed.save()

    feed = feed.update()
    feed = Feed.get_by_id(feed.pk)
    try:
        usersub = UserSubscription.objects.get(user=request.user, feed=feed)
    except UserSubscription.DoesNotExist:
        usersubs = UserSubscription.objects.filter(user=request.user, feed=original_feed)
        if usersubs:
            usersub = usersubs[0]
            usersub.switch_feed(feed, original_feed)
        else:
            fetch_history = MFetchHistory.feed(feed_id, timezone=timezone)
            return {
                "code": -1,
                "feed_fetch_history": fetch_history["feed_fetch_history"],
                "page_fetch_history": fetch_history["page_fetch_history"],
                "push_history": fetch_history["push_history"],
            }

    usersub.calculate_feed_scores(silent=False)

    feed.update_all_statistics()
    classifiers = get_classifiers_for_user(usersub.user, feed_id=usersub.feed_id)

    feeds = {
        original_feed.pk: usersub and usersub.canonical(full=True, classifiers=classifiers),
    }

    if feed and feed.has_feed_exception:
        code = -1

    fetch_history = MFetchHistory.feed(feed_id, timezone=timezone)
    return {
        "code": code,
        "feeds": feeds,
        "new_feed_id": usersub.feed_id,
        "feed_fetch_history": fetch_history["feed_fetch_history"],
        "page_fetch_history": fetch_history["page_fetch_history"],
        "push_history": fetch_history["push_history"],
    }


@ajax_login_required
@json.json_view
def exception_change_feed_link(request):
    feed_id = normalize_feed_id(request.POST.get("feed_id"))
    if not feed_id:
        return {"code": -1, "message": gettext("Missing or invalid feed id.")}

    feed = get_object_or_404(Feed, pk=feed_id)
    original_feed = feed
    feed_link = request.POST["feed_link"]
    timezone = request.user.profile.timezone
    code = -1

    try:
        validate_public_url(feed_link)
    except UnsafeUrlError:
        return {"code": -1, "message": BLOCKED_PRIVATE_URL_MESSAGE}

    # Branch to the feed at this link, broken or not (see exception_change_feed_address).
    logging.user(request, "~FRBranching feed by link: ~SB%s~SN to ~SB%s" % (feed.feed_link, feed_link))
    feed, created_branch, left_in_place = find_or_create_feed_for_branch(
        original_feed, feed.feed_address, feed_link
    )
    code = -1 if left_in_place else 1
    # As in exception_change_feed_address: an existing feed at this link is never
    # re-parented or locked, only switched to (forum #13860). apps/rss_feeds/views.py
    if created_branch and feed.pk != original_feed.pk:
        try:
            feed.branch_from_feed = original_feed.branch_from_feed or original_feed
        except Feed.DoesNotExist:
            feed.branch_from_feed = original_feed
        feed.feed_link_locked = True
        feed.save()

    feed = feed.update()
    feed = Feed.get_by_id(feed.pk)

    try:
        usersub = UserSubscription.objects.get(user=request.user, feed=feed)
    except UserSubscription.DoesNotExist:
        usersubs = UserSubscription.objects.filter(user=request.user, feed=original_feed)
        if usersubs:
            usersub = usersubs[0]
            usersub.switch_feed(feed, original_feed)
        else:
            fetch_history = MFetchHistory.feed(feed_id, timezone=timezone)
            return {
                "code": -1,
                "feed_fetch_history": fetch_history["feed_fetch_history"],
                "page_fetch_history": fetch_history["page_fetch_history"],
                "push_history": fetch_history["push_history"],
            }

    usersub.calculate_feed_scores(silent=False)

    feed.update_all_statistics()
    classifiers = get_classifiers_for_user(usersub.user, feed_id=usersub.feed_id)

    if feed and feed.has_feed_exception:
        code = -1

    feeds = {
        original_feed.pk: usersub.canonical(full=True, classifiers=classifiers),
    }
    fetch_history = MFetchHistory.feed(feed_id, timezone=timezone)
    return {
        "code": code,
        "feeds": feeds,
        "new_feed_id": usersub.feed_id,
        "feed_fetch_history": fetch_history["feed_fetch_history"],
        "page_fetch_history": fetch_history["page_fetch_history"],
        "push_history": fetch_history["push_history"],
    }


@login_required
def status(request):
    if not request.user.is_staff and not settings.DEBUG:
        logging.user(request, "~SKNON-STAFF VIEWING RSS FEEDS STATUS!")
        assert False
        return HttpResponseForbidden()
    minutes = int_argument(request.GET, "minutes", 1)
    now = datetime.datetime.now()
    hour_ago = now + datetime.timedelta(minutes=minutes)
    username = request.GET.get("user", "") or request.GET.get("username", "")
    if username == "all":
        feeds = Feed.objects.filter(next_scheduled_update__lte=hour_ago).order_by("next_scheduled_update")
    else:
        if username:
            user = User.objects.get(username=username)
        else:
            user = request.user
        usersubs = UserSubscription.objects.filter(user=user)
        feed_ids = usersubs.values("feed_id")
        if minutes > 0:
            feeds = Feed.objects.filter(pk__in=feed_ids, next_scheduled_update__lte=hour_ago).order_by(
                "next_scheduled_update"
            )
        else:
            feeds = Feed.objects.filter(pk__in=feed_ids, last_update__gte=hour_ago).order_by("-last_update")

    r = redis.Redis(connection_pool=settings.REDIS_FEED_UPDATE_POOL)
    queues = {
        "tasked_feeds": r.zcard("tasked_feeds"),
        "queued_feeds": r.scard("queued_feeds"),
        "scheduled_updates": r.zcard("scheduled_updates"),
    }
    return render(request, "rss_feeds/status.xhtml", {"feeds": feeds, "queues": queues})


@ratelimit(minutes=1, requests=30)
@never_cache
@json.json_view
@ajax_login_required
def original_text(request):
    # iOS sends a POST, web sends a GET
    GET_POST = getattr(request, request.method)
    story_id = GET_POST.get("story_id")
    feed_id = GET_POST.get("feed_id")
    story_hash = GET_POST.get("story_hash", None)
    force = is_true(GET_POST.get("force", False))
    cached_only = is_true(GET_POST.get("cached_only", False))
    debug = GET_POST.get("debug", False)

    if not story_hash and not story_id:
        return {"code": -1, "message": gettext("Missing story_hash."), "original_text": None, "failed": True}

    if story_hash:
        story, _ = MStory.find_story(story_hash=story_hash)
    else:
        story, _ = MStory.find_story(story_id=story_id, story_feed_id=feed_id)

    if not story:
        logging.user(request, "~FYFetching ~FGoriginal~FY story text: ~FRstory not found")
        return {"code": -1, "message": gettext("Story not found."), "original_text": None, "failed": True}

    from apps.reader.models import UserSubscription

    allowed = UserSubscription.objects.filter(
        user=request.user, feed_id=story.story_feed_id, active=True
    ).exists() or MStarredStory.objects.filter(
        user_id=request.user.pk, story_hash=story.story_hash
    ).exists()
    if not allowed:
        logging.user(request, "~FYFetching ~FGoriginal~FY story text: ~FRnot subscribed")
        return {"code": -1, "message": gettext("Story not found."), "original_text": None, "failed": True}

    cache_state = fulltext_cache.state(
        story.original_text_z, story.original_text_meta or {}, verify=True
    )
    if cached_only and not getattr(story, "original_text_z", None):
        # Reading the saved full text must never become an implicit network
        # fetch. Callers that want a fetch use the explicit force path.
        return {
            "feed_id": story.story_feed_id,
            "story_hash": story.story_hash,
            "original_text": None,
            "original_text_meta": story.original_text_meta or {},
            "failed": True,
            "reason": "no_cached_fulltext",
            "cached_only": True,
            "cache_revision": cache_state["cache_revision"],
            "content_sha256": cache_state["content_sha256"],
            "cache_valid": cache_state["valid"],
            "cache_verification": cache_state["verification"],
        }
    if cached_only and not (cache_state["available"] and cache_state["valid"]):
        # The blob exists but is corrupt, empty, invalidated or has a mismatched
        # fingerprint.  A cached-only read must not silently show another body.
        return {
            "feed_id": story.story_feed_id,
            "story_hash": story.story_hash,
            "original_text": None,
            "original_text_meta": story.original_text_meta or {},
            "failed": True,
            "reason": cache_state["reason"] or "cache_invalid",
            "cached_only": True,
            "cache_revision": cache_state["cache_revision"],
            "content_sha256": cache_state["content_sha256"],
            "cache_valid": cache_state["valid"],
            "cache_verification": cache_state["verification"],
            "cache_expected_sha256": cache_state["expected_sha256"],
        }
    if cached_only:
        # fetch_original_text(force=False) still runs the Google-consent cache
        # cleanup, which can drop the copy and continue into a network fetch;
        # cached-only reads must not do that.
        original_text = fulltext_cache.decode_text(story.original_text_z) or ""
    else:
        original_text = story.fetch_original_text(
            force=force, request=request, debug=debug
        )
        try:
            story = MStory.objects.get(pk=story.pk)
        except Exception:
            pass
        cache_state = fulltext_cache.state(
            story.original_text_z, story.original_text_meta or {}, verify=True
        )
    if original_text:
        # Fulltext is stored as fetched; sanitize + resolve lazy/srcset/picture media
        # on the way out so the reader never injects raw publisher markup.
        original_text = sanitize_story_html(
            normalize_media_html(original_text, story.story_permalink)
        ) or ""
    meta = story.original_text_meta or {}
    if (original_text and cache_state["available"] and cache_state["valid"]
            and cache_state["verification"] == "unverified_legacy"):
        # Legacy caches were stored before fingerprints existed.  We just read
        # and hashed the bytes; record that fingerprint once, conditionally on
        # the same blob still being current.
        upgraded = fulltext_cache.with_verified_meta(
            meta, cache_state, verified_at=datetime.datetime.now(datetime.timezone.utc).isoformat()
        )
        try:
            MStory.objects.filter(
                pk=story.pk, original_text_z=story.original_text_z
            ).update(set__original_text_meta=upgraded)
            story.original_text_meta = upgraded
            meta = upgraded
            cache_state["verification"] = "verified"
        except Exception:
            pass
    feed = Feed.get_for_route(story.story_feed_id)
    feed_route = feed.route_status() if feed is not None else dict(DIRECT_ROUTE, mode="unavailable", available=False, reason="feed_missing")

    return {
        "feed_id": story.story_feed_id,
        "story_hash": story.story_hash,
        "story_id": story.story_guid,
        "image_urls": story.image_urls,
        "secure_image_urls": Feed.secure_image_urls(story.image_urls),
        "original_text": original_text,
        "original_text_meta": meta,
        "cache_revision": cache_state["cache_revision"],
        "content_sha256": cache_state["content_sha256"],
        "cache_valid": cache_state["valid"],
        "cache_verification": cache_state["verification"],
        "cache_expected_sha256": cache_state["expected_sha256"],
        "refresh_failed": meta.get("status") == "refresh_failed",
        "feed_route": feed_route,
        "failed": not original_text or len(original_text) < 100,
        "cached_only": cached_only,
    }


@never_cache
@required_params("story_hash", method="GET")
@ajax_login_required
def original_story(request):
    story_hash = request.GET.get("story_hash")
    force = is_true(request.GET.get("force", False))
    debug = is_true(request.GET.get("debug", False))

    story, _ = MStory.find_story(story_hash=story_hash)

    if not story:
        logging.user(request, "~FYFetching ~FGoriginal~FY story page: ~FRstory not found")
        raise Http404

    # Same authorization as original_text: a logged-in account may only fetch the
    # original page of a story in its subscriptions or starred stories. Missing
    # and unauthorized stories both 404 so existence is not leaked.
    allowed = (
        UserSubscription.objects.filter(user=request.user, feed_id=story.story_feed_id).exists()
        or MStarredStory.objects.filter(user_id=request.user.pk, story_hash=story.story_hash).exists()
    )
    if not allowed:
        raise Http404

    original_page = story.fetch_original_page(force=force, request=request, debug=debug)

    return HttpResponse(original_page or "")


@required_params("story_hash", method="GET")
@json.json_view
@ajax_login_required
def story_changes(request):
    story_hash = request.GET.get("story_hash", None)
    show_changes = is_true(request.GET.get("show_changes", True))
    story, _ = MStory.find_story(story_hash=story_hash)
    if not story:
        logging.user(request, "~FYFetching ~FGoriginal~FY story page: ~FRstory not found")
        return {"code": -1, "message": gettext("Story not found."), "original_page": None, "failed": True}
    # Same authorization as original_text/original_story: story content is only
    # returned for a subscription or a starred copy, not for any logged-in account.
    allowed = (
        UserSubscription.objects.filter(user=request.user, feed_id=story.story_feed_id).exists()
        or MStarredStory.objects.filter(user_id=request.user.pk, story_hash=story.story_hash).exists()
    )
    if not allowed:
        return {"code": -1, "message": gettext("Story not found."), "original_page": None, "failed": True}

    return {"story": Feed.format_story(story, show_changes=show_changes)}


# --- Image proxy --------------------------------------------------------------
#
# Story images load through the server so CDNs that refuse hotlinked requests
# (403/418 without a matching Referer) still render, and so feeds whose admin
# selected a proxy route never leak the reader's IP to the publisher.
#
# Authorization is story-bound: the client sends story_hash + the image URL (and
# optionally a candidate index) from the story payload. The server rebuilds the
# trusted candidate list from that story's own image_urls + content + fulltext,
# verifies the current user subscribes to the feed (or starred the story), checks
# the URL is one of those candidates, and uses the feed's server-side route
# (Direct / profile / unavailable) -- a caller-supplied feed_id is only a
# consistency check and never selects the route. Legacy GET /imageproxy?url=
# still works, but only when the URL belongs to a story the user can read, and it
# uses that story's feed route so it cannot bypass a selected proxy.
#
# Redirects are followed one hop at a time with the shared SSRF validator and
# the feed's route re-checked before every hop. Disabled/unavailable routes fail
# closed with 503 and make zero outbound requests. Every response is private and
# no-store: route/identity decisions must never be reused from a shared cache.
# apps/rss_feeds/views.py

IMAGE_PROXY_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36"
)
IMAGE_PROXY_ACCEPT = "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"
IMAGE_PROXY_TIMEOUT = 20
IMAGE_PROXY_MAX_BYTES = 16 * 1024 * 1024
IMAGE_PROXY_MIN_BYTES = 1024
IMAGE_PROXY_MAX_REDIRECTS = 5
IMAGE_PROXY_REFERER_RETRY_STATUSES = (401, 403, 418, 451)
IMAGE_PROXY_CACHE_CONTROL = "private, no-store, max-age=0"
# 198.18.0.0/15 is allowed on purpose: this host runs a Clash-style fake-ip
# resolver, so public sites resolve into that benchmarking range and a guard
# there would reject exactly the images the proxy exists to rescue.
IMAGE_PROXY_ALLOWED_NETWORK = ipaddress.ip_network("198.18.0.0/15")
IMAGE_PROXY_MEDIA_TWIN = re.compile(r"^(.*)/media/(\d+)/(\d+)$")


def _image_proxy_validate(target):
    """The image proxy's own allowance on top of the shared SSRF validator.

    198.18.0.0/15 is the fake-IP range this host's proxy resolver answers with, so
    the public hostname resolves to a non-global address by design. The allowance is
    passed per request to url_safety instead of widening the global
    SSRF_ALLOWED_NETWORKS for every other fetcher.
    """
    return urlparse(
        validate_public_url(target, allowed_networks=[IMAGE_PROXY_ALLOWED_NETWORK])
    )


def _image_proxy_thumb_twin(target):
    try:
        parsed = urlparse(target)
    except ValueError:
        return None
    match = IMAGE_PROXY_MEDIA_TWIN.match(parsed.path)
    if not match:
        return None
    twin = parsed._replace(path="%s/thumb/%s/%s" % (match.group(1), match.group(2), match.group(3)))
    return twin.geturl()


def _image_proxy_normalize_url(url):
    """Canonical form used to compare a requested image with story candidates."""
    if not url or not isinstance(url, str):
        return None
    url = url.strip()
    if url.startswith("//"):
        url = "https:" + url
    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https") or not hostname:
        return None
    scheme = parsed.scheme.lower()
    host = hostname.lower()
    if ":" in host and not host.startswith("["):
        host = "[%s]" % host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = "%s:%s" % (host, port)
    else:
        netloc = host
    path = parsed.path or "/"
    return parsed._replace(scheme=scheme, netloc=netloc, path=path, fragment="").geturl()


def _image_proxy_scheme_variants(url):
    if not url:
        return []
    variants = [url]
    if url.startswith("http://"):
        variants.append("https://" + url[len("http://") :])
    elif url.startswith("https://"):
        variants.append("http://" + url[len("https://") :])
    return variants


def _image_proxy_story_html_sources(story):
    """HTML blobs that may hold this story's images (RSS content + cached fulltext)."""
    sources = []
    if hasattr(story, "story_content_str"):
        try:
            sources.append(story.story_content_str or "")
        except Exception:
            pass
    else:
        if getattr(story, "story_content", None):
            sources.append(story.story_content)
        elif getattr(story, "story_content_z", None):
            try:
                sources.append(zlib.decompress(story.story_content_z))
            except Exception:
                pass
    if getattr(story, "original_text_z", None):
        try:
            sources.append(zlib.decompress(story.original_text_z))
        except Exception:
            pass
    decoded = []
    for source in sources:
        if isinstance(source, bytes):
            source = source.decode("utf-8", "ignore")
        if source:
            decoded.append(source)
    return decoded


def _image_proxy_story_candidates(story):
    """Server-trusted image candidates for a story, including /thumb/ twins."""
    from apps.rss_feeds.models import _resolve_media_url

    base_url = getattr(story, "story_permalink", None)
    raw_urls = list(getattr(story, "image_urls", None) or [])
    for source in _image_proxy_story_html_sources(story):
        raw_urls.extend(extract_media_urls_from_html(source, base_url=base_url))

    ordered = []
    seen = set()

    def add(url):
        normalized = _image_proxy_normalize_url(url)
        if not normalized or normalized in seen:
            return
        seen.add(normalized)
        ordered.append(normalized)
        twin = _image_proxy_thumb_twin(normalized)
        if twin:
            twin_normalized = _image_proxy_normalize_url(twin)
            if twin_normalized and twin_normalized not in seen:
                seen.add(twin_normalized)
                ordered.append(twin_normalized)

    for raw_url in raw_urls:
        if not raw_url:
            continue
        resolved = _resolve_media_url(raw_url, base_url) if base_url else raw_url
        if resolved:
            add(resolved)
    return ordered


def _image_proxy_user_can_read(user, story):
    if not getattr(user, "is_authenticated", False):
        return False
    story_feed_id = getattr(story, "story_feed_id", None)
    story_hash = getattr(story, "story_hash", None)
    if story_feed_id and UserSubscription.objects.filter(user=user, feed_id=story_feed_id).exists():
        return True
    if story_hash and MStarredStory.objects.filter(user_id=user.pk, story_hash=story_hash).exists():
        return True
    return False


def _image_proxy_find_story_for_url(user, url):
    """Legacy ?url= path: resolve the URL to a story the user is allowed to read.

    Returns None unless the URL is in a subscribed or starred story's trusted
    candidates, so a caller-supplied URL can never pick another feed's route or
    turn the proxy into an arbitrary URL fetcher.
    """
    normalized = _image_proxy_normalize_url(url)
    if not normalized:
        return None
    variants = []
    for value in [url] + _image_proxy_scheme_variants(normalized):
        if value and value not in variants:
            variants.append(value)

    def matches(story):
        allowed = set()
        for candidate in _image_proxy_story_candidates(story):
            allowed.update(_image_proxy_scheme_variants(candidate))
        return normalized in allowed

    query = Q()
    for variant in variants:
        query |= Q(image_urls__contains=[variant])

    subscribed_ids = list(
        UserSubscription.objects.filter(user=user).values_list("feed_id", flat=True)
    )
    if subscribed_ids:
        for story in MStory.objects.filter(story_feed_id__in=subscribed_ids).filter(query)[:10]:
            if matches(story):
                return story

    for story in MStarredStory.objects.filter(user_id=user.pk).filter(query)[:10]:
        if matches(story):
            return story
    return None


def _image_proxy_get(target, referer=None, route_profile=None, route_guard=None):
    headers = {"User-Agent": IMAGE_PROXY_USER_AGENT, "Accept": IMAGE_PROXY_ACCEPT}
    if referer:
        headers["Referer"] = referer
    url = target
    # Validate the first hop here and every redirect target below, so a redirect to
    # a private host or a non-HTTP scheme is refused before it is requested.
    current_parsed = _image_proxy_validate(url)
    for _ in range(IMAGE_PROXY_MAX_REDIRECTS + 1):
        if route_guard is not None:
            # Re-resolve the feed route before every hop: a profile disabled or a
            # feed switched to another route mid-fetch must fail closed, not finish
            # over the old path.
            route_profile = route_guard()
        # safe_requests_request pins the connection to the address it validated and
        # caps the body with CURLOPT_MAXFILESIZE, so a redirect to a private host or
        # an endless image is refused before it reaches the reader.
        response = safe_requests_request(
            "GET",
            url,
            headers=headers,
            timeout=IMAGE_PROXY_TIMEOUT,
            allow_redirects=False,
            allowed_networks=[IMAGE_PROXY_ALLOWED_NETWORK],
            max_bytes=IMAGE_PROXY_MAX_BYTES + 1,
            route_profile=route_profile,
        )
        location = response.headers.get("Location")
        if response.is_redirect and location:
            response.close()
            next_url = urljoin(url, location)
            # Revalidate every redirect target against the SSRF policy before it is
            # requested; unsafe redirects abort the fetch instead of being followed.
            next_parsed = _image_proxy_validate(next_url)
            if (
                current_parsed.scheme.lower() != next_parsed.scheme.lower()
                or current_parsed.netloc.lower() != next_parsed.netloc.lower()
            ):
                # Never forward the publisher's Referer across origins.
                headers.pop("Referer", None)
            current_parsed = next_parsed
            url = next_url
            continue
        return response
    raise requests.TooManyRedirects("Exceeded %s redirects for %s" % (IMAGE_PROXY_MAX_REDIRECTS, target))


def _image_proxy_read_body(response):
    chunks = []
    total = 0
    truncated = False
    try:
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if not chunk:
                continue
            chunks.append(chunk)
            total += len(chunk)
            if total > IMAGE_PROXY_MAX_BYTES:
                truncated = True
                break
    except (requests.RequestException, urllib3.exceptions.HTTPError):
        # A connection that dies mid-transfer still leaves valid partial pixels.
        truncated = True
    finally:
        response.close()
    return b"".join(chunks), truncated


def _image_proxy_attempt(target, route_profile=None, route_guard=None):
    parsed = urlparse(target)

    response = None
    try:
        response = _image_proxy_get(
            target, route_profile=route_profile, route_guard=route_guard
        )
        if response.status_code in IMAGE_PROXY_REFERER_RETRY_STATUSES:
            logging.debug(
                "[imageproxy] %s for %s, retrying with its own referer"
                % (response.status_code, parsed.netloc)
            )
            response.close()
            response = _image_proxy_get(
                target,
                referer="%s://%s/" % (parsed.scheme, parsed.netloc),
                route_profile=route_profile,
                route_guard=route_guard,
            )
    except ResponseTooLargeError as e:
        if response is not None:
            response.close()
        logging.debug("[imageproxy] oversize response for %s: %s" % (parsed.netloc, e))
        return {"ok": False, "status": 502, "reason": "image larger than the proxy limit"}
    except ProxyRouteError as e:
        if response is not None:
            response.close()
        logging.debug("[imageproxy] route unavailable for %s: %s" % (parsed.netloc, e))
        return {"ok": False, "status": 503, "reason": "image route unavailable"}
    except (UnsafeUrlError, requests.RequestException, OSError, ValueError) as e:
        if response is not None:
            response.close()
        return {"ok": False, "status": 403, "reason": str(e)}

    try:
        if response.status_code >= 400:
            status = 404 if response.status_code == 404 else 502
            return {"ok": False, "status": status, "reason": "upstream %s" % response.status_code}

        content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if not content_type.startswith("image/"):
            return {"ok": False, "status": 502, "reason": "not an image (%s)" % (content_type or "no content-type")}

        declared = response.headers.get("Content-Length")
        if declared:
            try:
                if int(declared) > IMAGE_PROXY_MAX_BYTES:
                    return {"ok": False, "status": 502, "reason": "image larger than the proxy limit"}
            except ValueError:
                pass

        body, truncated = _image_proxy_read_body(response)
        if truncated:
            return {"ok": False, "status": 502, "reason": "truncated image response"}
        decoded = _image_proxy_validate_body(body)
        if not decoded["ok"]:
            return {"ok": False, "status": 502, "reason": decoded["reason"]}
        return {
            "ok": True,
            "body": body,
            "content_type": decoded["content_type"],
            "truncated": False,
            "host": parsed.netloc,
        }
    finally:
        response.close()


def _image_proxy_validate_body(body):
    """Decode the real image, not just its Content-Type or byte count.

    Small valid images are allowed; HTML challenge pages, SVG/active content,
    truncated files, oversized pixel bombs and unsupported formats are refused
    before anything is cached as a successful image.
    """
    if not body:
        return {"ok": False, "reason": "empty image response"}
    try:
        with Image.open(io.BytesIO(body)) as probe:
            image_format = (probe.format or "").upper()
            if image_format not in ("JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF"):
                return {"ok": False, "reason": "unsupported image format (%s)" % (image_format or "unknown")}
            width, height = probe.size
            if width <= 0 or height <= 0:
                return {"ok": False, "reason": "invalid image dimensions"}
            if width * height > 50_000_000:
                return {"ok": False, "reason": "image dimensions exceed the decode limit"}
            probe.verify()
        with Image.open(io.BytesIO(body)) as decoded:
            decoded.load()
            width, height = decoded.size
            if width <= 0 or height <= 0:
                return {"ok": False, "reason": "invalid decoded image dimensions"}
            image_format = (decoded.format or image_format).upper()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError) as e:
        return {"ok": False, "reason": "image decode failed: %s" % type(e).__name__}
    content_type = {
        "JPEG": "image/jpeg",
        "PNG": "image/png",
        "WEBP": "image/webp",
        "GIF": "image/gif",
        "BMP": "image/bmp",
        "TIFF": "image/tiff",
    }.get(image_format, "application/octet-stream")
    return {"ok": True, "content_type": content_type, "format": image_format, "width": width, "height": height}


def _image_proxy_private_headers(response):
    response["Cache-Control"] = IMAGE_PROXY_CACHE_CONTROL
    response["Pragma"] = "no-cache"
    response["Vary"] = "Cookie"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def _image_proxy_error(status, message):
    response = JsonResponse({"error": message}, status=status)
    return _image_proxy_private_headers(response)


@ajax_login_required
@ratelimit(minutes=1, requests=240)
def image_proxy(request):
    target = (request.GET.get("url") or "").strip()
    story_hash = (request.GET.get("story_hash") or "").strip()
    candidate_param = (request.GET.get("candidate") or "").strip()
    requested_feed_id = request.GET.get("feed_id")

    if not target and not candidate_param:
        return _image_proxy_error(400, "missing url")

    story = None
    if story_hash:
        if not MStory.RE_STORY_HASH.match(story_hash):
            return _image_proxy_error(403, "image not available")
        story = MStory.objects.filter(story_hash=story_hash).first()
        if story is None:
            return _image_proxy_error(403, "image not available")
        if requested_feed_id not in (None, ""):
            if str(requested_feed_id) != str(story.story_feed_id):
                # feed_id is never trusted for routing; a mismatch is simply rejected.
                return _image_proxy_error(403, "image not available")
    else:
        # Legacy ?url= compatibility: resolve the URL to a story this user can read
        # and use that story's feed route. Never trust a caller-supplied feed_id.
        story = _image_proxy_find_story_for_url(request.user, target)
        if story is None:
            return _image_proxy_error(403, "image not available")

    if not _image_proxy_user_can_read(request.user, story):
        return _image_proxy_error(403, "image not available")

    feed = Feed.get_for_route(story.story_feed_id)
    if feed is None:
        return _image_proxy_error(503, "image route unavailable")
    route = feed.route_status()
    if route["mode"] == "unavailable":
        # Disabled/invalid profile fails closed: no direct fallback, no outbound.
        return _image_proxy_error(503, "image route unavailable")
    expected_mode = route["mode"]

    candidates = _image_proxy_story_candidates(story)
    if not candidates:
        return _image_proxy_error(403, "image not authorized for this story")
    allowed = set()
    for candidate in candidates:
        allowed.update(_image_proxy_scheme_variants(candidate))

    chosen_index = None
    if candidate_param:
        try:
            chosen_index = int(candidate_param)
        except (TypeError, ValueError):
            return _image_proxy_error(403, "image not authorized for this story")
        if chosen_index < 0 or chosen_index >= len(candidates):
            return _image_proxy_error(403, "image not authorized for this story")
        if not target:
            target = candidates[chosen_index]

    normalized_target = _image_proxy_normalize_url(target)
    if normalized_target is None or normalized_target not in allowed:
        return _image_proxy_error(403, "image not authorized for this story")
    if chosen_index is not None:
        chosen_variants = _image_proxy_scheme_variants(candidates[chosen_index])
        if normalized_target not in chosen_variants:
            return _image_proxy_error(403, "image not authorized for this story")

    fetch_targets = [normalized_target]
    twin = _image_proxy_thumb_twin(normalized_target)
    if twin:
        twin_normalized = _image_proxy_normalize_url(twin)
        if twin_normalized and twin_normalized in allowed and twin_normalized not in fetch_targets:
            fetch_targets.append(twin_normalized)

    feed_id = story.story_feed_id

    def route_guard():
        current_feed = Feed.get_for_route(feed_id)
        if current_feed is None:
            raise ProxyRouteError("The selected feed route is no longer available.")
        current_route = current_feed.route_status()
        if current_route["mode"] != expected_mode or current_route["mode"] == "unavailable":
            raise ProxyRouteError("The selected feed route changed while fetching.")
        if current_route["mode"] == "proxy":
            if current_feed.route_profile is None:
                raise ProxyRouteError("The selected proxy route is not configured.")
            return current_feed.route_profile
        return None

    initial_profile = feed.route_profile if expected_mode == "proxy" else None
    failure = None
    for index, fetch_target in enumerate(fetch_targets):
        result = _image_proxy_attempt(
            fetch_target, route_profile=initial_profile, route_guard=route_guard
        )
        if result["ok"]:
            response = HttpResponse(result["body"], content_type=result["content_type"])
            response["Content-Length"] = str(len(result["body"]))
            _image_proxy_private_headers(response)
            response["X-Imageproxy-Host"] = result["host"]
            response["X-Imageproxy-Route"] = expected_mode
            if index > 0:
                response["X-Imageproxy-Fallback"] = "thumb"
            return response
        logging.debug("[imageproxy] %s for %s" % (result["reason"], fetch_target))
        failure = result
        if result["status"] == 503:
            break

    if failure is None:
        failure = {"status": 502, "reason": "fetch failed"}
    if failure["status"] == 503:
        return _image_proxy_error(503, "image route unavailable")
    return _image_proxy_error(failure["status"], failure["reason"])


# --- Feed network route settings ----------------------------------------------


def _network_route_profiles_payload():
    return [
        profile.canonical(include_admin_fields=True)
        for profile in NetworkRouteProfile.objects.all()
    ]


@never_cache
@ajax_login_required
@json.json_view
def feed_network_route(request):
    """Route + (for staff) profile choices for one feed.

    Ordinary subscribers may read the status of feeds they subscribe to; they get
    no profile list and can_edit is false. Non-subscribers get the same generic
    "Feed not found." answer as a missing feed.
    """
    feed_id = normalize_feed_id(request.GET.get("feed_id") or request.POST.get("feed_id"))
    feed = Feed.get_for_route(feed_id) if feed_id else None
    if feed is None:
        return {"code": -1, "message": gettext("Feed not found.")}
    is_staff = bool(request.user.is_staff)
    if not is_staff and not UserSubscription.objects.filter(user=request.user, feed_id=feed.pk).exists():
        return {"code": -1, "message": gettext("Feed not found.")}
    route = feed.route_status()
    return {
        "code": 1,
        "feed_id": feed.pk,
        "is_staff": is_staff,
        "can_edit": is_staff,
        "network_route": route,
        "selected_profile_id": feed.route_profile_id,
        "profiles": _network_route_profiles_payload() if is_staff else [],
    }


@never_cache
@ajax_login_required
@require_POST
@json.json_view
def save_feed_network_route(request):
    """Staff-only: bind a feed to Direct or a trusted proxy profile.

    Only route_profile changes; fetch intervals and scheduled updates are untouched,
    so switching routes does not trigger a refetch or any paid work.
    """
    if not request.user.is_staff:
        return {
            "code": -1,
            "message": gettext("You do not have permission to change shared network routing."),
        }
    feed_id = normalize_feed_id(request.POST.get("feed_id"))
    mode = (request.POST.get("mode") or "").strip().lower()
    profile_id = request.POST.get("profile_id")
    if not feed_id:
        return {"code": -1, "message": gettext("Feed not found.")}
    if mode not in ("direct", "profile"):
        return {"code": -1, "message": gettext("Choose Direct or a network route profile.")}

    with transaction.atomic():
        feed = Feed.objects.select_for_update().filter(pk=feed_id).first()
        if feed is None:
            return {"code": -1, "message": gettext("Feed not found.")}
        if mode == "direct":
            profile = None
        else:
            try:
                profile_pk = int(profile_id)
            except (TypeError, ValueError):
                return {"code": -1, "message": gettext("Choose a network route profile.")}
            profile = NetworkRouteProfile.objects.filter(pk=profile_pk).first()
            if profile is None:
                return {"code": -1, "message": gettext("Network route profile not found.")}
        changed = feed.route_profile_id != (profile.pk if profile is not None else None)
        if changed:
            feed.route_profile = profile
            feed.save(update_fields=["route_profile"])
        route = feed.route_status()
        invalidate_route_cache()

    if route["mode"] == "unavailable":
        message = gettext(
            "Saved, but this network route is unavailable. The feed will not fetch until it is fixed."
        )
    elif profile is not None:
        message = gettext("Saved. This feed now uses the %(profile)s network route.") % {
            "profile": profile.name
        }
    else:
        message = gettext("Saved. This feed now connects directly.")
    return {
        "code": 1,
        "feed_id": feed.pk,
        "message": message,
        "changed": changed,
        "network_route": route,
        "selected_profile_id": feed.route_profile_id,
        "profiles": _network_route_profiles_payload(),
    }


@never_cache
@ajax_login_required
@require_POST
@json.json_view
def test_feed_network_route(request):
    """Staff-only: bounded connectivity test against the feed's own address.

    The caller cannot pass a URL: the target is always the authorized feed's
    feed_address. One test per user+feed every 3 seconds; 10s timeout, one
    non-redirecting GET, at most 64 KiB read, using the feed's selected route.
    """
    if not request.user.is_staff:
        return {
            "code": -1,
            "message": gettext("You do not have permission to test network routing."),
        }
    feed_id = normalize_feed_id(request.POST.get("feed_id"))
    feed = Feed.get_for_route(feed_id) if feed_id else None
    if feed is None:
        return {"code": -1, "message": gettext("Feed not found.")}

    route = feed.route_status()
    if route["mode"] == "unavailable":
        return {
            "code": 1,
            "feed_id": feed.pk,
            "ok": False,
            "status": None,
            "http_status": None,
            "elapsed_ms": 0,
            "error": gettext("This network route is unavailable."),
            "reason": route["reason"],
            "tested_at": None,
            "url_host": "",
            "rss_state": feed_diagnostics._STATE_NOT_ATTEMPTED,
            "rss_reason": "route_unavailable",
            "rss_items": 0,
            "network_route": route,
        }

    rate_key = "rss_feeds:network_route_test:%s:%s" % (request.user.pk, feed.pk)
    try:
        allowed_to_test = cache.add(rate_key, 1, timeout=3)
    except Exception:
        # Fail closed: a broken cache must not remove the rate limit.
        allowed_to_test = False
    if not allowed_to_test:
        return {
            "code": -1,
            "message": gettext("Please wait a few seconds before testing this route again."),
        }

    target = feed.feed_address
    profile = feed.route_profile if route["mode"] == "proxy" else None
    started = time.monotonic()
    ok = False
    reachable = None
    status_code = None
    error = ""
    rss_state = feed_diagnostics._STATE_NOT_ATTEMPTED
    rss_reason = ""
    rss_items = 0
    response = None
    try:
        response = safe_requests_request(
            "GET",
            target,
            headers={"User-Agent": IMAGE_PROXY_USER_AGENT, "Accept": "*/*"},
            timeout=10,
            allow_redirects=False,
            max_bytes=65536,
            route_profile=profile,
        )
        status_code = response.status_code
        ok = 200 <= status_code < 400
        reachable = ok
        if not ok:
            error = "upstream status %s" % status_code
            rss_reason = feed_diagnostics.classify_http_status(status_code)
        elif status_code == 304:
            # Not Modified is a successful conditional answer, not a redirect
            # or a parse failure. This probe sends no conditional header, so it
            # should be rare; classify it without pretending a body was parsed.
            rss_reason = "not_modified"
        elif 300 <= status_code < 400:
            # Reachable, but a redirect is not a parsed feed. We do not follow it
            # here: the target URL was validated for the saved route.
            rss_reason = "http_redirect"
        else:
            body = b""
            limit = feed_diagnostics.PROBE_BODY_LIMIT
            truncated = False
            for chunk in response.iter_content(chunk_size=8192):
                if not chunk:
                    continue
                if len(body) + len(chunk) > limit:
                    body += chunk[: max(0, limit - len(body))]
                    truncated = True
                    break
                body += chunk
            parsed = feed_diagnostics.parse_rss_body(body, truncated=truncated)
            rss_state = parsed["state"]
            rss_reason = parsed["reason"]
            rss_items = parsed["items"]
            if rss_state in (
                feed_diagnostics._STATE_INVALID,
                feed_diagnostics._STATE_INCOMPLETE,
            ):
                error = "feed parse: %s" % (rss_reason or rss_state)
    except ProxyRouteError:
        # Keep proxy hostnames, credentials and remote error bodies out of the
        # response and the shared cache. The stable reason code is what the UI
        # translates and what the operator can act on.
        error = "route unavailable"
        rss_reason = "route_unavailable"
    except UnsafeUrlError:
        error = "blocked url"
        rss_reason = "blocked_url"
    except ResponseTooLargeError:
        # The server stopped reading at the cap before the status was known:
        # reachability is unknown, not a definite failure.
        error = "response too large"
        reachable = None
        rss_state = feed_diagnostics._STATE_INCOMPLETE
        rss_reason = "body_too_large"
    except requests.RequestException as e:
        rss_reason = feed_diagnostics.classify_network_error(e)
        error = "network error: %s" % rss_reason
    except (OSError, ValueError) as e:
        rss_reason = feed_diagnostics.classify_network_error(e)
        error = "network error: %s" % rss_reason
    finally:
        if response is not None:
            try:
                response.close()
            except Exception:
                pass

    elapsed_ms = int((time.monotonic() - started) * 1000)
    tested_at = datetime.datetime.now(datetime.timezone.utc)
    if profile is not None:
        profile.last_test_at = tested_at
        profile.last_test_ok = ok
        profile.last_test_ms = elapsed_ms
        profile.last_test_error = error[:255]
        profile.save(update_fields=["last_test_at", "last_test_ok", "last_test_ms", "last_test_error"])

    binding = feed_diagnostics.binding_for_feed(feed, route)
    probe = {
        "tested_at": tested_at.isoformat(),
        "http_status": status_code,
        "reachable": reachable,
        "state": rss_state,
        "reason": rss_reason,
        "items": rss_items,
        "error": error[:200],
        "binding": binding,
    }
    feed_diagnostics.store_probe(feed.pk, probe, binding=binding)

    try:
        url_host = urlparse(target).hostname or ""
    except ValueError:
        url_host = ""
    return {
        "code": 1,
        "feed_id": feed.pk,
        "ok": ok,
        "status": status_code,
        "http_status": status_code,
        "elapsed_ms": elapsed_ms,
        "error": error,
        "tested_at": tested_at.isoformat(),
        "url_host": url_host,
        "route": route["mode"],
        "network_route": route,
        "reachable": reachable,
        "rss_state": rss_state,
        "rss_reason": rss_reason,
        "rss_items": rss_items,
        "probe": probe,
    }
