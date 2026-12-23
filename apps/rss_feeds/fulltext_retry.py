"""R49/R50: stable retry semantics shared by the worker, poll and queue endpoint.

The browser must not infer recoverability from translated copy or HTTP status.
Every terminal batch item gets a machine retry class; the queue endpoint
rechecks it before accepting a retry, so hiding a button is not the policy.

R50 separates three outcomes that used to collapse into "permanent":

* ``rss_no_better`` — extraction succeeded but the RSS body is already as good;
  this is not a failure and must not be shown as a red error;
* ``retryable`` — a transient transport/worker condition, subject to the
  server-side cooldown and depth limit;
* ``unknown`` — no trustworthy classification.  Unknown is not advertised as
  retryable, but it is also not mislabeled permanent.
"""
RETRYABLE = "retryable"
PERMANENT = "permanent"
SAVED = "saved"
PENDING = "pending"
NO_BETTER = "rss_no_better"
UNKNOWN = "unknown"

# Extraction succeeded, but replacing the RSS body would not improve the
# reading copy.  A retry repeats the same comparison.
NO_BETTER_REASONS = frozenset({
    "quality_not_better",
    "rss_better",
    "existing_better",
})

# Reasons that describe a terminal policy/route condition.  A retry would only
# repeat the same refusal without new information.
PERMANENT_REASONS = frozenset({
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
    "http_permanent",
    "blocked",
})

# Transient fetch/worker conditions.  The user may retry after the cooldown.
RETRYABLE_REASONS = frozenset({
    "http_error",
    "fetch_error",
    "network_error",
    "no_candidates",
    "empty",
    "cache_missing",
    "cache_invalid",
    "cache_unreadable",
    "cache_empty",
    "cache_digest_mismatch",
    "cache_too_large",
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
    if reason in NO_BETTER_REASONS:
        return NO_BETTER
    if reason in PERMANENT_REASONS:
        return PERMANENT
    if reason in RETRYABLE_REASONS:
        return RETRYABLE
    if status in ("timeout",):
        return RETRYABLE
    # An unclassified blocked/no_fulltext condition is not advertised as
    # retryable, but it is not evidence of a permanent policy refusal either.
    return UNKNOWN
