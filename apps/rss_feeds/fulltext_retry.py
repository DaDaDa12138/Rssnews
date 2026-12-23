"""R49: stable retry semantics shared by the worker, poll and queue endpoint.

The browser must not infer recoverability from translated copy or HTTP status.
Every terminal batch item gets a machine retry class; the queue endpoint
rechecks it before accepting a retry, so hiding a button is not the policy.
"""

RETRYABLE = "retryable"
PERMANENT = "permanent"
SAVED = "saved"
PENDING = "pending"

# Reasons that describe a terminal condition for the current story/route.  A
# retry would only repeat the same refusal without new information.
PERMANENT_REASONS = frozenset({
    "quality_not_better",
    "rss_better",
    "existing_better",
    "banned_url",
    "unsafe_url",
    "embedded_shell",
    "not_authorized",
    "feed_missing",
    "story_missing",
    "route_unavailable",
    "access_blocked",
    "blocked_url",
    "consent_wall",
    "stale_job",
    "user_missing",
    "queue_unavailable",
    "batch_error",
})

# Transient fetch/worker conditions.  The user may retry after the cooldown.
RETRYABLE_REASONS = frozenset({
    "http_error",
    "fetch_error",
    "no_candidates",
    "empty",
    "cache_missing",
    "cache_invalid",
    "cache_unreadable",
    "cache_empty",
    "batch_time_limit",
    "timeout",
})


def classify(status, reason):
    """Return a stable retry class for a terminal item state."""
    if status in ("saved", "existing_fulltext"):
        return SAVED
    if status in ("queued", "running"):
        return PENDING
    reason = reason or ""
    if reason in PERMANENT_REASONS:
        return PERMANENT
    if reason in RETRYABLE_REASONS:
        return RETRYABLE
    if status in ("timeout",):
        return RETRYABLE
    # Unknown blocked/no_fulltext conditions are not advertised as retryable.
    return PERMANENT
