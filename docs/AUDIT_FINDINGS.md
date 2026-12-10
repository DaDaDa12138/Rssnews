# Production audit findings

This is the cross-round register for defects and risks found by inspecting the
real deployment. IDs are stable. The R06 report and `R06_SUMMARY.json` use the
same IDs. Evidence is redacted; no article bodies, private feed URLs, tokens or
host credentials belong here.

## Coverage in R06

| Area | Status | Window / method |
| --- | --- | --- |
| Web container and application log | CHECKED | 1 h and 24 h, `docker logs`, bounded grep/aggregation |
| PostgreSQL log and duplicate-key errors | CHECKED | 24 h, error-line aggregation only |
| Redis log | CHECKED | 24 h |
| Reverse proxy | PARTIAL | 24 h status aggregation; access log has no upstream host field |
| Core worker and beat | CHECKED | process table, heartbeat, queue depth, task samples |
| AI worker and provider | CHECKED | env, DB settings, process table, health endpoint; live provider NOT_RUN |
| Feed success and stale feeds | CHECKED | bounded SQL aggregates |
| Event clusters, members and corrections | CHECKED | bounded SQL aggregates |
| AI digest lifecycle | CHECKED | status counts and old pending/running query |
| HTTPS, headers, exposed ports | CHECKED | `curl -I`, `ss`, `docker ps` |
| Backups, images and disk | CHECKED | sizes and manifests only |
| Log secret scan | CHECKED | count-only scan for key-shaped strings |
| Production fault injection | NOT_RUN | explicitly out of scope |

## Findings

### PROD-001 — Database says AI is enabled, deployment does not
- Severity: P1
- Category: configuration / AI lifecycle
- Discovery: R06, production runtime
- Environment: production
- Affected version: `eb13e0d-20261210-1511`
- Confidence: CONFIRMED
- Evidence: `reader_aisettings.enabled=true`, endpoint and model present, API-key
  length 62; container `AI_ENABLED=False`, `AI_WORKER_ENABLED=True`; no AI worker
  process; `/_health/ai` returned 503 `restart_required`.
- Impact: the reader can save an enabled AI configuration that no process will
  consume. A restart alone does not fix it because the environment gate stays off.
- Root cause: two independent switches (DB row and deployment env) with no
  single effective-state contract.
- Action: added `ai_worker.status()` and `configuration_mismatch`; health and
  synchronous entry points now expose the real capability instead of a restart hint.
- Status: FIXED in code; production remains deliberately not enabled until the
  owner authorizes live calls and supplies a bounded budget.
- Remaining risk: the owner must set `AI_ENABLED=true` and a budget, then restart,
  before any live call. No provider call or cost was produced in R06.

### PROD-002 — Zero budget and zero concurrency mean unlimited spend
- Severity: P1
- Category: AI cost control
- Discovery: R06, source review plus production row
- Confidence: CONFIRMED
- Evidence: `daily_token_budget=0`, `monthly_token_budget=0`,
  `max_concurrent=0`; `ai_budget.limits()` treats zero as "gate off"; the
  provider key is present.
- Impact: if the worker were started without changing the row, calls would be
  unbounded.
- Action: `budget_required` state blocks synchronous and background calls unless a
  positive budget exists or the deployment explicitly sets
  `AI_ALLOW_UNBOUNDED_BUDGET=true`. Compose passes the flag through.
- Status: FIXED in code; production row intentionally left unchanged.
- Remaining risk: an operator can still opt into unbounded spending explicitly;
  that is now a visible deployment decision, not an accidental default.

### PROD-003 — Duplicate story-hash insert race
- Severity: P2
- Category: feed ingestion / database
- Discovery: R06, PostgreSQL log
- Confidence: CONFIRMED
- Evidence: 3 `duplicate key value violates unique constraint
  "uniq_stories_story_hash"` errors in the 24 h window; zero duplicate hashes in
  the table; no task exception in the web log.
- Impact: a fetch task can lose one insert and log a database error; the unique
  constraint prevents duplicate rows. No user-visible corruption observed.
- Root cause: concurrent insert path not fully serialized; exact caller still
  under investigation.
- Action: registered; no blind retry added because that could duplicate side effects.
- Status: INVESTIGATING.
- Remaining risk: recurring log noise and a possible lost update under concurrent
  delivery. Needs a targeted reproduction in an isolated database.

### PROD-004 — Seven active feeds stale for 39–42 days
- Severity: P3
- Category: feed health / cleanup
- Confidence: CONFIRMED
- Evidence: feed IDs 1, 5, 7, 8, 9, 11, 40 have `active=true`,
  `active_subscribers=0`, and `last_update` 39–42 days old. Feed 7 has exception
  code 404; feed 11 has `errors_since_good=4`.
- Impact: no subscriber impact; wasted scheduler attention and stale rows.
- Action: none in R06; do not delete without owner confirmation.
- Status: OPEN.
- Remaining risk: low; a future cleanup command should be explicit and reversible.

### PROD-005 — Recent stories waiting for clustering
- Severity: P3
- Category: event clustering backlog
- Confidence: SUSPECTED
- Evidence: 23 stories in the last 72 h have `cluster_checked=false`; 61 clusters
  and 107 members exist; no orphan members.
- Impact: those stories may lack an event badge until the next batch.
- Action: inspect next scheduled batch; no code change yet.
- Status: INVESTIGATING.
- Remaining risk: low; batch is bounded by design.

### PROD-006 — Backup and image accumulation
- Severity: P3
- Category: disk / operations
- Confidence: CONFIRMED
- Evidence: `/srv/backups` 1.2 GB; Docker images 12.16 GB with 8.719 GB
  reclaimable; no global prune was run.
- Impact: disk headroom is currently adequate (57 GB free), but old artifacts
  accumulate across rounds.
- Action: registered; retain real backups until an explicit retention policy is
  approved.
- Status: OPEN.
- Remaining risk: low now, medium over many rounds.

### PROD-007 — Audit queries polluted the PostgreSQL error log
- Severity: P3
- Category: audit process
- Confidence: CONFIRMED
- Evidence: five R06 audit queries produced syntax/table errors in the PostgreSQL
  log while probing schema names.
- Impact: transient log noise only; no application query was affected.
- Action: stop using shell-expanded dollar quoting; use bounded, prevalidated SQL.
- Status: MITIGATED.
- Remaining risk: none for the product; the audit log now contains five extra errors.

### PROD-008 — Live AI provider was not verified
- Severity: P2
- Category: AI verification
- Confidence: UNVERIFIED
- Evidence: no authorized live call was made; only a mock endpoint was used in
  development. The DB key exists but is not exercised.
- Impact: `AI_LIVE_PROVIDER_VERIFIED` is false; latency, model behavior and actual
  billing remain unknown.
- Action: keep the capability off until the owner authorizes a bounded live test.
- Status: DEFERRED.
- Remaining risk: a future enablement can still fail at the provider boundary.

### PROD-009 — Reverse-proxy scanner noise
- Severity: P3
- Category: external traffic
- Confidence: CONFIRMED
- Evidence: 24 h proxy aggregation: 1681×404, 132×200, 116×400, 18×405, 0×5xx;
  errors are `open()` failures for scanner paths such as `/boaform/...`.
- Impact: log volume only; no application 5xx and no `newsblur.uhi.site` error line.
- Action: none; outside the application.
- Status: EXTERNAL.

### PROD-010 — Solo-worker heartbeat starvation remains a known risk
- Severity: P3
- Category: worker scheduling
- Confidence: SUSPECTED
- Evidence: no missed-heartbeat or drift line in the current 47-minute container
  window; historical rounds observed drift during long solo tasks.
- Impact: a long feed task can delay beat/heartbeat; health may briefly look stale.
- Action: retain the existing heartbeat freshness check; no R06 change.
- Status: PARTIAL / inherited.

### PROD-011 — Q&A keyword retrieval fell back to unrelated stories
- Severity: P3
- Category: AI Q&A relevance
- Discovery: R06, local browser and source review
- Environment: local
- Confidence: CONFIRMED
- Evidence: a natural-language question produced a query containing `is in`; full-text search returned no rows and `ai_ask` silently selected the latest stories. A short keyword question returned the correct synthetic report.
- Impact: an answer could be grounded in unrelated articles while looking authoritative.
- Root cause: incomplete English stopword list plus no term-reduction fallback.
- Action: added short function words and retry with the first 3/2/1 query terms before the latest-story fallback.
- Status: FIXED; targeted Q&A tests and browser verification pass.
- Remaining risk: the no-match fallback is still not visibly labelled; register for a later UX pass.

### PROD-012 — Ask button depended on the saved-search view
- Severity: P3
- Category: AI Q&A UI
- Discovery: R06, local browser
- Environment: local
- Confidence: CONFIRMED
- Evidence: a synthetic user with no saved searches saw the Ask button, but clicking it did nothing; the delegated handler was scoped to `#NB-saved-searches`.
- Impact: new readers without saved searches could not open Q&A.
- Root cause: the button lives in the saved-search header but its handler was delegated only through the SavedSearches view.
- Action: added a document-level `.NB-ai-ask` handler; `AskDialog.open()` is idempotent.
- Status: FIXED; synthetic-only desktop and mobile screenshots captured.
- Remaining risk: the button remains visually grouped with saved searches.

## R06 post-deploy recheck

- Image `rssnews/web:6448883-20261210-1647`, `.deploy-state phase=succeeded`, DB 67, pending 0.
- live/ready/worker 200; `/_health/ai` 503 `configuration_mismatch`; budget
  `bounded=false`, `allow_unbounded=false`; `sync_allowed=false`.
- Authenticated temporary-user smoke: login 302, feeds 200, event browse 200,
  `/reader/ai/ask` 200 with actionable `code=-1`; temporary user deleted.
- Post-deploy 20 m: 123 container lines, 0 errors, 0 missed heartbeat, queues 0/0,
  2 users/44 feeds/5033 stories/62 clusters/108 members/0 corrections.
- The production AI row was intentionally not changed; no live provider call or cost.
