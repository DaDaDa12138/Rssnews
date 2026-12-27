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

## R12 update (2026-12-12)

Coverage: Web/Gunicorn, PostgreSQL, Redis, AI worker, Beat, feeds/events, AI budget, backups, images, disk. Production image `6d7d99c-ci-1`; 1h web 0 ERROR; health live/ready/worker/AI 200; restarts 0/OOM false. Full backup `full-20261212-003419` verified by isolated restore.

New findings (full evidence in `docs/reports/R12_FINDINGS.json`):

- `R12-AI-001` image/empty body reached provider — FIXED_VERIFIED: preflight rejects before reserve/provider; production image story produced no attempt/usage.
- `R12-AI-002` `[[...]]` markers in brief/notification — FIXED_VERIFIED: brief template sanitizer and notification body stripper.
- `R12-SEC-003` non-staff preferences exposed host capacity — FIXED_VERIFIED: 403 + hidden row.
- `R12-UI-004` Ask long scope pushed submit outside dialog — FIXED_VERIFIED: grid/min-width/96px submit.
- `R12-UI-005` notification modal clipped after async rows — FIXED_VERIFIED: `self` receiver + resize.
- `R12-UI-006` brief advanced details clipped — FIXED_VERIFIED: details resize.
- `R12-UI-007` mobile More sheet stays behind notifications/briefs — OPEN.
- `R12-UI-008` 360/390 feed header clipped — OPEN.
- `R12-UI-009` 390 article column ~250px — OPEN.
- `R12-I18N-010` topic placeholders English — OPEN.
- `R12-I18N-011` English `1 feeds` — PARTIAL.
- `R12-OPS-012` release lacked full backup gate — FIXED_VERIFIED: PostgreSQL + Redis + media, SHA256 + isolated restore.

Historical `PROD-003` and `PROD-028` are now FIXED_VERIFIED in `R12_FINDINGS.json`; other R11 OPEN/PARTIAL items remain as recorded there.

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
- Impact: log volume only; no application 5xx and no `newsblur.example.com` error line.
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

## Coverage in R07

| Area | Status | Window / method |
| --- | --- | --- |
| Web container and application log | CHECKED | 1 h and 24 h `docker logs`; 147 and 28,770 lines; 0 ERROR |
| PostgreSQL log | CHECKED | 24 h error aggregation; 3 duplicate-key, 11 audit-query errors |
| Redis | CHECKED | 24 h; 0 errors; queues 0/0 |
| Reverse proxy | CHECKED | 24 h status aggregation; 0 upstream 5xx |
| Core worker, beat and AI worker | CHECKED | process table, heartbeat, queue depth, real task consumption |
| AI effective state | CHECKED | DB row, container env, health, separate `-Q ai` worker |
| Live provider | CHECKED | direct bounded probe plus real application calls |
| Real AI features | CHECKED | summaries, digests, topic, event, Q&A, background, cache |
| Feed success and stale feeds | CHECKED | bounded SQL; 7 stale zero-subscriber feeds |
| Event clusters and corrections | CHECKED | 65 clusters / 113 members / 0 corrections / 0 unclustered in 72 h |
| AI task lifecycle | CHECKED | 27 historical digests done; background digest observed pending→done |
| HTTPS, headers, ports, secrets | CHECKED | `curl -I`, `ss`, header and key-shape scans |
| Backups, images, disk | CHECKED | full backup verified; 114 images; 56 GB free |
| Production fault injection | NOT_RUN | explicitly out of scope |
| Multi-day cost and retention | PARTIAL | one-day usage and current backup/image sizes only |

## R07 status changes

| ID | R07 status | Evidence |
| --- | --- | --- |
| PROD-001 | VERIFIED_CLOSED | `AI_ENABLED=true`, health 200 `ok`, separate AI worker running |
| PROD-002 | VERIFIED_CLOSED | finite 2,000,000/day, 10,000,000/month, concurrency 2; real calls stayed within budget |
| PROD-003 | OPEN | 3 new duplicate-key errors in the 24 h window; no user-visible corruption |
| PROD-004 | OPEN | still 7 active zero-subscriber feeds stale >7 days; no deletion |
| PROD-005 | VERIFIED_CLOSED for the window | 0 unclustered stories in 72 h; 65 clusters / 113 members |
| PROD-006 | OPEN | 1.3 GB backups, 114 images; retention not changed |
| PROD-007 | PARTIAL | 11 new audit-query errors from bad remote quoting; process fix not yet enforced |
| PROD-008 | VERIFIED_CLOSED | real provider probe and real summaries/digests/Q&A succeeded |
| PROD-009 | EXTERNAL | scanner 404 noise unchanged; no upstream 5xx |
| PROD-010 | PARTIAL | no missed heartbeat in the observed window; solo core worker remains |
| PROD-011 | VERIFIED_CLOSED | no-match returns `retrieval=no_match` with no model call; no latest-story fallback |
| PROD-012 | VERIFIED_CLOSED | document-level handler, Chinese label, mobile floating entry |

## New findings

### PROD-013 — Real single-story summary crashed on an MStory row
- Severity: P1
- Category: AI summary runtime
- Discovery: R07, production, first real call
- Confidence: CONFIRMED
- Evidence: `AttributeError: 'MStory' object has no attribute 'feed_id'` at
  `apps/reader/views/ai.py:51`; the endpoint returned 500. The model field is
  `story_feed_id`.
- Impact: the first real summary after enabling AI failed; no user data was
  changed and no provider cost was incurred for the failed request.
- Root cause: code assumed a `feed_id` attribute that the model does not expose.
- Action: use `story.story_feed_id`; added an endpoint test with a real `MStory`.
- Status: FIXED and VERIFIED_CLOSED; ten real summaries then returned code 1.
- Remaining risk: low; the test now exercises the model row rather than a mock.

### PROD-014 — Repeated Q&A bypassed the cache and billed again
- Severity: P2
- Category: AI cache / cost
- Discovery: R07, production
- Confidence: CONFIRMED
- Evidence: two identical questions produced two answers and the usage counter
  increased twice; `ai_ask` always passed `refresh=True`.
- Impact: unnecessary provider calls and spend for repeat questions.
- Root cause: the view did not distinguish a user-requested refresh from an
  ordinary repeat.
- Action: `refresh=bool(payload.get("refresh"))`; added a cache-reuse test.
- Status: FIXED and VERIFIED_CLOSED; a production repeat returned the identical
  answer and only the first request was billed.
- Remaining risk: low; explicit `refresh=true` still intentionally re-calls.

### PROD-015 — Long answers and the mobile Q&A entry were unusable
- Severity: P2
- Category: AI Q&A UI / mobile
- Discovery: R07, production browser
- Confidence: CONFIRMED
- Evidence: a cited answer made the dialog 1714 px tall in a 390x844 viewport
  with no internal scroll; the saved-search Ask button sat at `x=-241` in the
  off-canvas sidebar.
- Impact: mobile readers could not reach the answer bottom or open Q&A without
  discovering the drawer.
- Root cause: no viewport height cap on the dialog; the only Ask entry lived in
  a desktop-oriented sidebar header.
- Action: `max-height:calc(100vh - 96px); overflow-y:auto`; mobile-only floating
  `提问` button; wrapped saved-search header; translation and token fixes.
- Status: FIXED and VERIFIED_CLOSED; dialog 748 px, bottom 768 < 844, scroll 1902;
  floating button at x318/y732 opens the dialog.
- Remaining risk: low; desktop layout unchanged.

### PROD-016 — Model Markdown and boilerplate terms degraded output
- Severity: P3
- Category: AI output / retrieval
- Discovery: R07, real production outputs
- Confidence: CONFIRMED
- Evidence: event output contained a literal `## Event summary`; Q&A contained
  `**bold**`; the term `report` caused a false-positive relaxed retrieval.
- Impact: raw formatting in a plain-text UI and avoidable unrelated evidence.
- Root cause: no output normalization; generic newsroom words were not stopwords.
- Action: `clean_model_text` strips leading heading marks and bold markers while
  preserving `[[...]]` citations; added boilerplate stopwords; tests cover both.
- Status: FIXED; deployed in `fba43e5-20261210-1855`.
- Remaining risk: tables, backticks and nested lists can still appear; a full
  Markdown renderer is out of scope.

### PROD-017 — Provider currency cost is not observable
- Severity: P3
- Category: AI cost transparency
- Discovery: R07, provider responses
- Confidence: UNVERIFIED
- Evidence: responses expose token usage but no currency amount; the provider
  dashboard/plan is not available to this process. R07 recorded 200,201 tokens,
  not a currency figure.
- Impact: token usage is controlled, but actual spend cannot be independently
  reconciled from the application.
- Action: record actual/estimated/unknown usage separately; do not report cost as
  zero or free.
- Status: OPEN / EXTERNAL.
- Remaining risk: medium until the owner reconciles the provider invoice.

## R07 post-deploy recheck

- Image `rssnews/web:a851cf4-20261210-1926`, `.deploy-state phase=succeeded`,
  previous `aa66736-20261210-1915`, DB 67.
- live/ready/worker 200; `/_health/ai` 200 `ok`, queue 0, budgets 2,000,000 /
  10,000,000, concurrency 2, `sync_allowed` and `background_allowed` true.
- Real provider/model: `auto/deepseek-v4.1-flash` via the configured endpoint.
- Real feature calls: 10 summaries, 1 multi-feed digest, 1 topic digest, 1 event
  analysis, Q&A across all/feed/folder/topic/event, 1 no-match, 1 background
  70-story digest, 1 cache repeat. All intended calls returned code 1; the only
  500 was PROD-013, fixed before the final image.
- Usage: 30 provider calls, 170,416 prompt + 29,785 completion = 200,201 tokens;
  currency cost UNKNOWN.
- Data after cleanup: 2 users, 44 feeds, 5,033 stories, 37 subscriptions, 65
  clusters, 113 members, 0 corrections, 27 digests; 7 stale zero-subscriber
  feeds; 0 unclustered in 72 h. Temporary `r07_probe` user and topic deleted.
- Logs before the final observation: web 147 lines/1 h and 24 h, 0
  ERROR/Traceback/Warning; PG 3 duplicate-key + 11 audit-query errors; Redis 0.

## Coverage in R08

| Area | Status | Window / method |
| --- | --- | --- |
| Web container / Gunicorn | CHECKED | 20 min after final deploy; `docker logs`, 145 lines |
| Application error log | CHECKED | `errors.log`, tail 400 lines of `newsblur.log` |
| PostgreSQL / Redis logs | CHECKED | 20 min, ERROR counts |
| AI worker, health, queues | CHECKED | `/_health/ai`, `/_health/ready`, process table, LLEN |
| Scheduled briefs and notifications | CHECKED | temporary user; manual + automatic run; DB and page |
| Feeds, events, AI data | CHECKED | `audit_diagnostics --hours 24`, 59.6 ms, 0 errors |
| Migration / image / backup | CHECKED | deploy state, `showmigrations`, docker inspect |
| Host / container resources | CHECKED | `/proc/meminfo`, `df`, `docker stats` |
| Reverse proxy / HTTPS | PARTIAL | inherited R07 evidence; not rescanned |
| Fault injection / SIGKILL | NOT_RUN | out of scope this round |

## R08 findings

### PROD-018 — Event member references a deleted story
- Severity: P3
- Category: data integrity / events
- Discovery: R08, production audit
- Environment: production
- Affected version: `c72edab-20261211-0950`
- Confidence: CONFIRMED
- Evidence: `audit_diagnostics` reports `orphan_members=1`; member 129 references `10:109aa2`, absent from `MStory`.
- Impact: an event can retain a source that cannot be opened or verified.
- Root cause: unknown; likely a trim/delete path does not remove members. Not reproduced in a controlled deletion.
- Current status: OPEN
- Action taken: registered only; no destructive cleanup.
- Remaining risk: low now, grows with trim frequency.
- Recommended next action: reproduce a legal story trim in an isolated DB, then add bounded reconcile.

### PROD-019 — Scheduled notification title bypassed translation
- Severity: P3
- Category: i18n / notifications
- Discovery: R08, production real run
- Environment: production
- Affected version: `29425bd-20261211-0938`
- Confidence: CONFIRMED
- Evidence: title `Scheduled brief ready: R08 生产验证简报` under zh-Hans.
- Impact: mixed-language notification title.
- Root cause: literal string concatenation, not a gettext format string.
- Fix: `c72edab` uses `gettext("Scheduled brief ready: %(name)s")` and a zh_Hans translation.
- Verification: image shell returns `定时简报已就绪：测试`; production deployed. Existing probe notifications were deleted before a new post-fix notification was generated.
- Current status: VERIFIED_CLOSED
- Remaining risk: low; keep format strings translated.

### PROD-020 — Brief page ignored persisted story fields
- Severity: P3
- Category: UI / brief page
- Discovery: R08, dev fixture then production page
- Environment: development + production
- Affected version: `29425bd-20261211-0938`
- Confidence: CONFIRMED
- Evidence: stored sections use `story_title`/`story_permalink`; view read only `title`/`permalink`, so no source links rendered.
- Impact: notification link shows a summary but no sources.
- Root cause: view mapping did not match the persisted section schema.
- Fix: accept both shapes; sanitize links to http/https.
- Verification: dev page rendered 3 links; production brief 57 returned 200/21,852 bytes before probe cleanup.
- Current status: VERIFIED_CLOSED
- Remaining risk: low; add a template assertion for source links.

### PROD-021 — Notification action labels remain English
- Severity: P3
- Category: i18n / UI
- Discovery: R08, browser verification
- Environment: production/dev zh-Hans
- Affected version: `c72edab-20261211-0950`
- Confidence: CONFIRMED
- Evidence: dialog shows `Mark read` and `Mark all read`; djangojs catalog lacks these msgids.
- Impact: cosmetic mixed language; function works.
- Root cause: new JS strings not added to the contextual catalog.
- Current status: VERIFIED_CLOSED
- Action taken: R09 added the two zh_Hans msgids with a catalog-aware edit and compiled the catalog.
- Verification: browser shows `标为已读` / `全部标为已读`; deployed in `b12586c`.
- Recommended next action: keep the action labels in the zh-Hans screenshot gate.

### PROD-022 — In-app notifications have no retention policy
- Severity: P3
- Category: operations / notifications
- Discovery: R08, code review
- Environment: production
- Affected version: `c72edab-20261211-0950`
- Confidence: CONFIRMED
- Evidence: no cleanup task or age filter; production had 0 rows after probe cleanup.
- Impact: read notifications accumulate for long-running users.
- Root cause: storage added without a retention job.
- Current status: VERIFIED_CLOSED
- Action taken: `ReapReaderNotifications` deletes read rows older than 90 days and caps read history at 500 with a bounded `Subquery`; unread rows are never deleted.
- Verification: retention tests pass; deployed in `b12586c`. First production daily run still pending.
- Recommended next action: monitor the first daily run and tune only with evidence.

## R09 coverage

| Area | Result | Evidence |
| --- | --- | --- |
| Production pre-deploy audit | CHECKED | `audit_diagnostics --hours 24`, 2026-12-11T03:15:58Z, 60–85 ms, 0 errors |
| Production post-deploy audit | CHECKED | 2026-12-11T04:12:25Z, 85.4 ms, 0 errors; health live/ready/worker/AI 200 |
| Web / PG / Redis logs | CHECKED | post-deploy 67 web lines, 0 error; PG/Redis 0; pre-deploy 24h web 1,513 lines, 0 error |
| AI effective state | CHECKED | bounded 2,000,000/day, 10,000,000/month, concurrency 2; queues 0 |
| Natural Beat schedule | CHECKED | two real UTC occurrences, no manual dispatcher; runs 4 and 6 done |
| AI digest + notification | CHECKED | digests 59/61, 5 stories each, Chinese title, `/reader/ai/brief/59` and `/61` |
| Sent-story manifest | CHECKED | digest 61 `options.sent` has 5 hashes, omitted 0, truncated false |
| UI feature inventory | CHECKED | 64 rows, 37 PASS / 16 PARTIAL / 11 FIXED / 0 BROKEN |
| UI screenshots | CHECKED | 67 (9 baseline + 58 after), desktop 1440x900 and mobile 390x844, zh/en, light/dark |
| Responsive / accessibility | PARTIAL | 390x844 and 44px targets pass; 360px, 200% zoom, screen reader NOT_RUN |
| Production browser full flow | PARTIAL | temporary user verified schedule/notification/AI; UI screenshots use synthetic dev data |
| Backup / image / migration | CHECKED | two 15M dumps, 68 migrations, image ID recorded, no OOM/restarts |
| Fault injection | NOT_RUN | SIGKILL/Redis/migration failure drills remain out of scope |

## R09 findings

### PROD-023 — JSON brief endpoint was shadowed by the HTML brief page view
- Severity: P2
- Discovery: R09 code review
- Evidence: `apps/reader/views/__init__.py` imported `scheduled_digests` last; `^ai/brief/?$` called the page function with the wrong signature.
- Impact: the JSON POST endpoint would 500 after the page view landed.
- Fix: page function renamed `ai_brief_page`, page route named `ai-brief-page`; JSON route keeps `views.ai_brief`.
- Verification: `test_json_brief_endpoint_is_not_the_html_brief_page` and full suite pass; deployed.
- Current status: FIXED

### PROD-024 — Background AI digest task defaulted to the core Celery queue
- Severity: P2
- Discovery: R09 code review
- Evidence: `TaskAIDigest` was declared without `queue="ai"`, so `.delay()` from scope/ask landed on the core worker.
- Impact: AI work could compete with RSS/beat work and delay both.
- Fix: `@app.task(name="ai-digest-run", queue="ai")`; production queues stay 0.
- Current status: FIXED

### PROD-025 — Scope digest forced a cache refresh on every request
- Severity: P2
- Discovery: R09 reliability review
- Evidence: `ai_scope_digest` did not read a `refresh` flag and always requested fresh model output.
- Impact: repeated scope requests billed again and bypassed the cache.
- Fix: explicit `refresh` flag; default requests reuse the cache; test added.
- Current status: FIXED

### PROD-026 — Notification retention loaded every read row into memory
- Severity: P3
- Discovery: R09 code review
- Evidence: first retention implementation materialized all read IDs.
- Impact: memory grew with notification history.
- Fix: bounded `Subquery` of newest keep rows; unread never deleted.
- Current status: FIXED

### PROD-027 — Mobile sheet cancel action fell below the viewport
- Severity: P3
- Discovery: R09 browser verification
- Evidence: 669 px panel with 730 px content at 390x844.
- Impact: dismiss action required unmarked scrolling.
- Fix: 90vh panel, 44px rows; cancel bottom 828 px.
- Current status: FIXED

### PROD-028 — Scheduled and manual AI tasks share one global budget
- Severity: P2
- Discovery: R09 source review and natural runs
- Evidence: only global daily/monthly/concurrency limits; scheduled dispatch consumes the same counters as manual Q&A/digests.
- Impact: a scheduled burst can consume the allowance expected for interactive use.
- Current status: OPEN
- Action taken: registered as `automatic_budget=NOT_IMPLEMENTED`; no quota split in R09.
- Recommended next action: per-kind subquota/reservation plus bounded backpressure, tested against manual availability.

### UI-001..UI-012
The 12 UI findings are recorded with evidence and status in `docs/reports/R09_FINDINGS.json` and `docs/reports/R09_SCREENSHOT_INDEX.md`: crowded header, brief list/editor, weekday, raw feed IDs, advanced options, English actions, article tools, Ask scope, mobile entries, no-match copy, clipped brief actions, and tracking menu layering. All are FIXED in `3766d00`/`b12586c`; no BROKEN row remains.

## R10 更新（2026-12-11，工作树，未部署）

R10 以 v0.10.0 `b12586c` 为基线，完成只读生产审计、界面收敛、移动 Ask、AI 自动子配额、provider 尝试记录和重复键竞态修复。完整记录见 `docs/reports/R10_FINDINGS.json`（42 条）。

状态变化：

| ID | R10 状态 | 说明 |
| --- | --- | --- |
| PROD-003 | FIXED_PENDING_DEPLOY | PostgreSQL advisory-xact-lock 插入路径；并发 fixture `[True, False]`、count=1；待部署 |
| PROD-018 | VERIFIED_CLOSED | R10 生产审计 75 clusters/125 members/0 orphan |
| PROD-022 | PARTIAL | 保留任务默认 dry-run；物理删除未启用 |
| PROD-028 | FIXED_PENDING_DEPLOY | 自动任务 30% 子配额、manual 保留全局余量；待部署 |
| UI-014 | OPEN | 英文 1440px 筛选标签末字符裁切（`ALL · NEWES`） |
| UI-015 | OPEN | 移动提醒弹窗顶部锚定，可用但未垂直居中 |

仍 OPEN/PARTIAL：PROD-004、006、007、010、017、022。R10 没有把“代码已改”写成“生产已验证”；发布被 2,048 MiB 资源门禁阻断，证据在 `docs/reports/R10_evidence/gates/`。

## R11 更新（2026-12-11，生产 44d50d9-ci）

R11 以 v0.10.0 `b12586c` 为基线，完成托管构建、不可变镜像部署、真实生产 UI/AI/自然调度复验。完整发现见 `docs/reports/R11_FINDINGS.json`（50 条）；本文件保留稳定 ID 与状态变化。

### 覆盖

| Area | Status | Window / method |
| --- | --- | --- |
| Web/Gunicorn/proxy | CHECKED | 30m logs, health, headers |
| PostgreSQL | CHECKED | 30m error count; 0 |
| Redis/cache | CHECKED | run_id, keys, budget counters |
| Core worker/beat | CHECKED | heartbeat, queue depth |
| AI worker/provider | CHECKED | 8 attempts, 50,886 tokens, real answers |
| Schedules/notifications | CHECKED | run 7, digest 68, notification 6 |
| Feed freshness | PARTIAL | 7 inactive >30d; PROD-004 |
| Backups/images/disk | CHECKED | full backup PASS; 4 images kept |
| Provider currency cost | PARTIAL | invoice/price table still UNKNOWN |
| Retention execution | PARTIAL | dry-run only; no owner authorization |
| Accessibility/200% zoom | PARTIAL | 50 screenshots; reflow still clips |
| Fault injection | N/A | out of scope |

### 状态变化

| ID | R11 状态 | 说明 |
| --- | --- | --- |
| PROD-003 | VERIFIED_CLOSED | advisory-xact-lock 已部署；30m PG 0 ERROR，无新 duplicate-key |
| PROD-028 | VERIFIED_CLOSED | 自动 run 7 计 5,421/600,000；manual 未消耗 auto；attempts 8/UNKNOWN 0 |
| PROD-006 | PARTIAL | 手工清理 50 个旧 tag、保留 4 镜像；无定时保留任务 |
| PROD-022 | PARTIAL | 保留任务仍默认 dry-run，生产通知未删除 |
| UI-014 | OPEN | 英文 1440px 仍显示 `ALL · NEWE…` 裁切 |
| UI-015 | PARTIAL | 桌面提醒弹窗已居中；390x844 仍顶部锚定 |
| PROD-004/007/010/017 | OPEN/PARTIAL | stale feeds、审计查询噪声、单 worker 心跳、币种成本 |

新增 `R11-UI-016..018`、`R11-AI-019..020`、`R11-A11Y-021`、`R11-OPS-022`、`R11-UI-023`：提醒弹窗 recenter、高级简报 resize、英文复数、brief 方括号、空正文摘要、200% reflow、发布前全量备份、Ask scope 资源时序。

## R26 更新（2026-12-18，生产 44a97ee-ci-74）

R26 只读生产审计覆盖部署后 15.9 分钟窗口（`2026-12-18T02:08:01Z`–`02:23:57Z`），完整证据见 `docs/reports/R26_evidence/runtime/` 与 `docs/reports/R26_DEVELOPMENT_REPORT.md`。本轮未新增生产 `PROD-NNN`；R26 的 16 条界面/状态发现记录在 `docs/reports/R26_FINDINGS.json`。

| Area | Status | Window / method |
| --- | --- | --- |
| Web/Gunicorn/proxy | CHECKED | live/ready 200; 0 error/traceback log lines |
| PostgreSQL | CHECKED | ready database ok; backup 60 tables; isolated restore PASS |
| Redis/cache | CHECKED | ready redis ok; backup 3,451 keys; restore PASS |
| Core worker/beat | CHECKED | worker health 200, age 17.2s (<120s) |
| AI worker/provider | CHECKED | AI health 200, state ok, queue 0, age 1.4s; no R26 provider calls |
| Backups/images/disk | CHECKED | full backup verified; disk 98G total / 39G used / 54G free (42%) |
| Existing account data | CHECKED | 2 users / 44 feeds / 5,315 stories / 10 saved / 31 digests / 0 topics / 0 tags / 37 subscriptions after probe cleanup |
| Provider currency cost | UNKNOWN | ledger tokens/attempts only; invoice not reconciled |
| Fault injection | N/A | out of scope |

## R28 更新（2026-12-18，生产 2d50fd0-ci-78）

R28 只读生产审计覆盖部署后窗口（`2026-12-18T08:09:06Z` 起，约 29.6 分钟观察）；完整证据见 `docs/reports/R28_EVIDENCE.zip`、`docs/reports/R28_DEVELOPMENT_REPORT.md` 与 `/opt/dsh-projects/rssnews/runs/r28-prod-final/`。本轮未新增生产 `PROD-NNN`；15 条摘要/测试/证据发现记录在 `docs/reports/R28_FINDINGS.json`（全部 `VERIFIED_CLOSED`）。

| Area | Status | Window / method |
| --- | --- | --- |
| Web/Gunicorn/proxy | CHECKED | live/ready 200; 观察期日志错误 0；静态 manifest `5c8deb5a28bf` |
| PostgreSQL | CHECKED | ready database ok；完整备份 60 张表；隔离恢复 PASS |
| Redis/cache | CHECKED | ready redis ok；备份 3456 keys；恢复 PASS；来源/生成单飞锁依赖共享缓存 |
| Core worker/beat | CHECKED | worker health 200；无 restart；日志错误 0 |
| AI worker/provider | CHECKED | AI health 200；未调用付费 provider；账本 4,268,868 tokens / 539 attempts 不变 |
| Backups/images/disk | CHECKED | `/srv/backups/full-20261218-160042` 验证；磁盘 53G+ 可用（45% used） |
| Existing account data | CHECKED | 探针清理后 2 users / 44 feeds / 5222 stories / 10 saved / 31 digests / 0 topics / 0 tags / 37 subscriptions |
| Reading/grid evidence | CHECKED | 合成只读探针 214–220；34 张截图；无 provider POST；无页面错误 |
| Provider currency cost | UNKNOWN | 只有 ledger tokens/attempts；未对账 provider 发票 |
| Fault injection | N/A | 本轮范围外 |

## R29 更新（2026-12-18，生产 300afe4-ci-79）

R29 只读生产审计覆盖部署后窗口（`2026-12-18T11:08:22Z`–`2026-12-18T11:37:57Z`，约 29.6 分钟观察）；完整证据见 `docs/reports/R29_EVIDENCE.zip`、`docs/reports/R29_DEVELOPMENT_REPORT.md` 与 `/opt/dsh-projects/rssnews/runs/r29-prod-after/`、`r29-prod-final/`。本轮未新增生产 `PROD-NNN`；12 条锁/流/终态/引用/证据发现记录在 `docs/reports/R29_FINDINGS.json`（全部 `VERIFIED_CLOSED`）。

| Area | Status | Window / method |
| --- | --- | --- |
| Web/Gunicorn/proxy | CHECKED | live/ready 200；观察期日志错误 0；静态 manifest `14e32ec5cc45`；版本 v0.29.0 |
| PostgreSQL | CHECKED | ready database ok；完整备份 60 张表；隔离恢复 PASS；无迁移 |
| Redis/cache | CHECKED | ready redis ok；备份 3463 keys（隔离恢复 3459 keys）PASS；来源/生成锁使用 SET NX + Lua compare-delete/renew；流 publish/read 使用 Lua 原子脚本 |
| Core worker/beat | CHECKED | worker health 200；无 restart；观察期日志错误 0 |
| AI worker/provider | CHECKED | AI health 200；未调用付费 provider；账本 4,268,868 tokens / 539 attempts 不变；探针只用缓存来源与合成文档 |
| Backups/images/disk | CHECKED | `/srv/backups/full-20261218-190149` 验证；磁盘 52G+ 可用（45% used） |
| Existing account data | CHECKED | 探针清理后 2 users / 44 feeds / 5127 stories / 10 saved / 31 digests / 0 topics / 0 tags / 37 subscriptions |
| Idempotency/stream evidence | CHECKED | 24 R29 tests；996 full；120 targeted ×3；Node 13；真实 parser 5；共享 Redis 并发/独立事务；生产只读探针 221–227 |
| Reading/grid evidence | CHECKED | 33 张生产截图 + 33 张本地截图；视口/PNG 0 不一致；800–2560 网格 18 卡；长文 2026/1254 中心主题 1/3/6；无 provider POST、无页面错误 |
| Provider currency cost | UNKNOWN | 只有 ledger tokens/attempts；未对账 provider 发票 |
| Fault injection | N/A | 本轮范围外；并发竞争由本地确定性 barrier 测试复现，不在生产注入故障 |

状态说明：R29 修复了来源/生成延迟取锁、snapshot 文本与游标分裂、取消/失败终态竞争、多引用第二 hash、锁所有权释放、来源 owner 失败自动二次调用、缓存驱逐/ pending 恢复、空数组序列化和 UI 证据尺寸；R28 的 `PROD-*` 旧状态不变，R29 没有新增生产级 `PROD-NNN`。`R29-REAL-PROVIDER` 因本轮零付费调用保留 PARTIAL，不能用合成探针、mock provider 或共享 Redis 测试替代真实 provider 账单/限流证据。

## R41 更新（2026-12-21，生产 2033f39 / v0.41.0）

R41 只读生产核验覆盖部署后 15 分钟观察窗口（`2026-12-21T12:49:14Z` 起 30 个采样）；完整证据见 `docs/reports/R41_DEVELOPMENT_REPORT.md`、`docs/reports/R41_FINDINGS.json`、`docs/reports/R41_PRODUCT_ACCEPTANCE.json` 与 `docs/reports/R41_EVIDENCE.zip`。R41 保留 R40 的 432 条历史（含 ID/状态历史），追加 `R41-001..013`；历史 `R39-004/R39-005/R39-006/R40-005/R40-006/R38-006` 仍为 PARTIAL，`R40-009` 在 R41 以外部 manifest 证据关闭。详细状态以 `R41_FINDINGS.json` 为准。

| Area | Status | Window / method |
| --- | --- | --- |
| Web/Gunicorn/proxy | CHECKED | live/ready/worker/ai 200；观察期 web 日志错误 0；最终 runtime `2033f39`、镜像 `rssnews/web:2033f39-20261221-2034` |
| Parser strict/shadow | CHECKED | allowlist 1/21/22；fresh refresh 全部 mode=shadow、used=python、rust_ok=true、attempt/ingest 匹配；feed1 6 content 差异，feed21/22 零差异（R41-005 OPEN，不启用 canary） |
| Diagnostics/UI | CHECKED | 生产 health 简洁层+可展开详情，1440/390；R41 browser 11 checks、R40 5 checks；本地 fixture 不冒充生产 |
| Reader table/cache | CHECKED | 生产 cached-only `22:7af99e` 200；表格 9/8 行、390 表宽 358/页宽 390、无页面错误；R39 同故事 before/after；force/cached 竞态本地通过 |
| Backup | CHECKED | `/srv/backups/full-20261221-203605` 23M；PG 61 表/7 摘要、Redis 分库/抽样、media 6651 entries 实际抽取/可读性三 gate PASS；无迁移；R41-012 跨介质原子性、R41-013 损坏/legacy CI 缺口仍 OPEN |
| CI/release assets | CHECKED | CI `50800794075` 7/7 success；外部 `/static/staticfiles.json` sha `a8a24...`、no-cache/CDN-Cache-Control no-cache、x-static-cache MISS；页面加载 manifest 对应 `common.eed86171c7da.js` |
| Account/data cleanup | CHECKED | `r41probe` 删除，users=2/feeds=45/stories=5434/subs=38；临时 replay DB/Redis 清理；AI ledger 33/578/4,686,734 不变 |
| Limits | PARTIAL | R41-005 feed1 严格差异；R41-011 profile 仅 3/45 allowlist、bench 等权合成；R41-012 跨介质、R41-013 备份失败分支 CI；R40-006/R39-004 物理 200% zoom/任意复杂表；R41 未重做暗色生产截图 |

## R42 更新（2026-12-22，生产 81b89fb / v0.42.0）

R42 只读生产核验覆盖部署后观察窗口（`2026-12-21T16:40:27Z`–`16:56:14Z`，30 个采样）；完整证据见 `docs/reports/R42_DEVELOPMENT_REPORT.md`、`docs/reports/R42_FINDINGS.json`、`docs/reports/R42_PRODUCT_ACCEPTANCE.json`、`docs/reports/R42_EVIDENCE.zip` 与 `docs/reports/R42_UI_EVIDENCE.zip`。R42 保留 R41 的 445 条历史（含 ID/状态历史），追加 `R42-001..013`，共 458 条；`R41-013` 因负向 CI 覆盖关闭，`R30-017` 经 R42 复核关闭，`R41-011` 从 OPEN 改为 PARTIAL。详细状态以 `R42_FINDINGS.json` 为准。

| Area | Status | Window / method |
| --- | --- | --- |
| Web/Gunicorn/proxy | CHECKED | live/ready/worker/ai 200；观察期 30/30 samples health 200；web 日志错误 0；最终 runtime `81b89fb`、镜像 `rssnews/web:81b89fb-20261222-0033` |
| Parser strict/shadow | CHECKED | allowlist 1/21/22；fresh refresh 全部 mode=shadow、used=python、rust_ok=true、attempt/ingest 匹配；feed1 20 entries/3 metadata 差异，feed21 38/0，feed22 20/0；仍不启用 canary（R42-004 OPEN） |
| Parser state/diagnostics | CHECKED | R42 17 tests、R39-R42 adapter 73 tests、R41+R42 25 tests；严格 v2 state、0.25s 锁、generation/CAS、probe 分离；诊断 TTL 到期窗口未单独测（R42-002 PARTIAL） |
| Reader/UI | CHECKED | 生产 zh-Hans health 3 行、两篇故事 1440/390 + grid；`22:7af99e` 表格 9/8 行、390 表宽 358/页宽 390；R42 browser 9 checks、R41 11、R40 5；生产强制刷新/暗色/物理 zoom 未做（R42-008 PARTIAL） |
| Backup | CHECKED | `/srv/backups/full-20261222-003446` 24M；PG 61 表/7 摘要、Redis 分库/抽样、media 6651 entries/6604 files/2 symlinks/11888731 bytes PASS；无迁移；4 个负向 verifier fixture 进入 deploy CI；跨介质原子性仍 OPEN（R41-012/R42-012） |
| CI/release assets | CHECKED | CI `50846389040` 7/7 success；actions 固定 checkout v7.0.1/setup-python v7.1.0/setup-node v7.2.0；外部 manifest `bca5...` no-cache、x-static-cache MISS；common bundle `b59e...` 与 manifest 一致；SBOM 63 Rust components；base image/uv 未固定（R42-013 OPEN） |
| Account/data cleanup | CHECKED | `r42probe` 删除，users=2/feeds=45/stories=5439/subs=38/starred=10；AI ledger 33/578/4,686,734 不变；磁盘 68% used/31G free；无 web error |
| Observation | CHECKED | 30/30 samples health 200，`16:40:27Z`–`16:56:14Z`；峰值 CPU web 11.03% / PG 8.58% / Redis 4.04%；内存 web 360.2MiB / PG 432.6MiB / Redis 19.8MiB |
| Limits | PARTIAL | R42-004 feed1 3 metadata；R42-005 rust_first replay 2 feeds/6 stories 本地 host binary；R42-006 单次 45-feed profile、无 24h 自然 cohort；R42-002 TTL；R42-008 生产 force/dark/物理 zoom；R42-012 跨介质；R42-013 base/uv |

## R43 更新（2026-12-22，生产 d18feb2 / v0.43.0）

R43 只读生产核验覆盖部署后观察窗口（`2026-12-22T02:21:24Z`–`02:37:11Z`，30 个采样）；完整证据见 `docs/reports/R43_DEVELOPMENT_REPORT.md`、`docs/reports/R43_FINDINGS.json`、`docs/reports/R43_PRODUCT_ACCEPTANCE.json`、`docs/reports/R43_EVIDENCE.zip` 与 `docs/reports/R43_UI_EVIDENCE.zip`。R43 保留 R42 的 458 条历史（含 ID/状态历史），追加 `R43-001..011`，共 469 条；`R42-004`、`R42-008`、`R42-013` 在 R43 关闭，`R42-005` 从 OPEN 改为 PARTIAL。详细状态以 `R43_FINDINGS.json` 为准。

| Area | Status | Window / method |
| --- | --- | --- |
| Web/Gunicorn/proxy | CHECKED | live/ready/worker/ai 200；观察期 30/30 samples health 200；web 日志错误 0；最终 runtime `d18feb2`、镜像 `rssnews/web:d18feb2-20261222-1010` |
| Parser strict/shadow | CHECKED | allowlist 1/21/22；fresh refresh 全部 mode=shadow、used=python、rust_ok=true、attempt/ingest 匹配；feed1 20/0、feed21 40/0、feed22 20/0；仍不启用 canary |
| Parser state/diagnostics | CHECKED | R43 17 tests、R39-R43 adapter 90 tests；huge int/FIFO/dangling/write/cooldown/generation/slot 覆盖；generation/epoch、expected CAS、同代不同 attempt 拒绝；probe 分离；诊断 TTL 窗口未单独测（R42-002 PARTIAL） |
| Telemetry | PARTIAL | collector + summarize command；2026-12-22 部分日：parse 74 / refresh 61（scheduled 44、forced 17）/ ingest 10、mismatch yes 17；无 24h 自然日分母（R43-005 PARTIAL） |
| Reader/UI | CHECKED | 生产 zh-Hans 两篇真实故事（mygo、Ars）1440/390 + grid；mygo 表格/图片；暗色 390、真实 page scale 2、强制刷新后中文日期更新；health 3 行 0 mismatch；R43 browser 5、R42 browser 9、static 9 |
| Benchmark/decision | PARTIAL | 22 个唯一 corpus 文件、6 cohort、coverage 44/45=0.9778；rust_only p50 6.46ms/p95 264.326ms，python 10.322/443.510；2-16KiB cohort p50 -0.7% 未过门，5/6 eligible；决策 SHADOW_ONLY；单次 profile、无 24h cohort（R43-008 PARTIAL） |
| Backup | CHECKED | `/srv/backups/full-20261222-100646` 23M；PG/Redis/media PASS；verifier 保留必需组件、稳定键与 4 个负向测试；跨介质原子性仍 OPEN（R41-012/R42-012，R43-009 PARTIAL） |
| CI/release assets | CHECKED | CI `50949732663` 7/7 success；actions 固定；base image 固定 `python:3.13-slim@sha256:168d3a5d...`、`UV_VERSION=0.14.0`；SBOM 63 Rust components；外部 manifest `ecc9edbc...` no-cache、x-static-cache MISS |
| Account/data cleanup | CHECKED | `r43probe` 删除，users=2/feeds=45/stories=5449/subs=38；磁盘 69% used/29G free；AI ledger 33/579/4,693,779（较 R42 +1 manual/7,045 tokens，非 R43 调用） |
| Observation | CHECKED | 30/30 samples health 200，`02:21:24Z`–`02:37:11Z`；峰值 CPU web 93.61% / PG 16.34% / Redis 6.72%；内存 web 451.2MiB / PG 422.0MiB / Redis 19.7MiB；仅 15 分钟窗口，非 24h 峰值 |
| Limits | PARTIAL | R43-005 无 24h 自然 telemetry；R43-007 同镜像独立 replay 未跑；R43-008 单 profile/2-16KiB 门未过；R43-009/R41-012 跨介质备份；R42-002 TTL；Rust 仍 SHADOW_ONLY |

## R44 更新（2026-12-22，生产 9231886 / v0.44.0）

R44 只读生产核验覆盖部署后观察窗口（`2026-12-22T04:50:56Z`–`05:06:41Z`，30 个采样）；完整证据见 `docs/reports/R44_DEVELOPMENT_REPORT.md`、`docs/reports/R44_FINDINGS.json`、`docs/reports/R44_PRODUCT_ACCEPTANCE.json`、`docs/reports/R44_EVIDENCE.zip` 与 `docs/reports/R44_UI_EVIDENCE.zip`。R44 保留 R43 的 469 条历史（含 ID/状态历史），追加 `R44-001..013`，共 482 条；详细状态以 `R44_FINDINGS.json` 为准。

| Area | Status | Window / method |
| --- | --- | --- |
| Web/Gunicorn/proxy | CHECKED | live/ready/worker/ai 200；观察期 30/30 samples health 200；web 日志错误 0；最终 runtime `9231886`、镜像 `rssnews/web:9231886-20261222-1235` |
| Parser state/diagnostics | CHECKED | Lua 原子 epoch/generation（无 TTL，最新开始者胜出）；probe/真实刷新分离；CAS 与迟到 ingest 拒绝；R42-R44 43 tests；生产 feeds 1/21/22 零 mismatch、attempt/ingest 匹配 |
| Rust state boundary | CHECKED | 同目录 fd、锁/读写共用、迟到成功保护、写失败 fail-closed；新增 3 项边界测试；真实 `rust_first` 跳过 feedparser |
| Telemetry | PARTIAL | v2 parse_started/completed 47、parse_error 17、refresh 41（scheduled 35/forced 6）、ingest 6；v1 attempts 205（refresh 190/forced 24/ingest 19）；窗口 2 天且部分日，24h 自然覆盖有限 |
| Reader/UI | PARTIAL | 生产两篇真实故事（mygo、Mercedes-AMG GT 55）normal/grid 1440/390、中文日期、dark 390、force refresh、CDP page_scale 2；health 3 行中文生命周期；物理缩放与本地表格键盘滚动未验证 |
| Health workspace | CHECKED | 3 行（22/1/21）正常；最近尝试/最近成功更新均为 12:43；中文翻译 16 条；UTC 序列化修复 |
| Benchmark/decision | CHECKED | 22 唯一 corpus ×10；SHADOW_ONLY；profile/benchmark coverage 0.9778；`production_promotion_allowed=false`；`--allow-adoption` 仍 SHADOW_ONLY/review false |
| Same-OCI replay | CHECKED | 最终镜像 9231886 独立回放 2 feeds/6 stories；consumer state 相等；rust_first ingest matched；第三次 lease lost 预期 |
| Backup | PARTIAL | `/srv/backups/full-20261222-124033` 24M；PG/Redis/media PASS；media-members 逐成员 SHA/CRC/size/symlink、tar 目录成员修复与负向测试；未执行完整 restore reconciliation |
| CI/release assets | CHECKED | CI `50973021682` 7/7；actions/base/uv/Rust builder pinned；外部 manifest `3161fdab...` no-cache、x-static-cache MISS；生产部署成功 |
| Account/data cleanup | CHECKED | `r44probe` 删除，users=2/feeds=45/stories=5457/subs=38；AI ledger 33/579/4,693,779 不变；磁盘 70% used/29G free |
| Observation | CHECKED | 30/30 samples health 200，`04:50:56Z`–`05:06:41Z`；峰值 CPU web 27.65% / PG 3.10% / Redis 2.62%；内存 web 375.3MiB / PG 446.1MiB / Redis 24.27MiB；15 分钟窗口，非 24h 峰值 |
| Limits | PARTIAL | 物理浏览器缩放、本地表格键盘滚动、24h 完整 telemetry、restore reconciliation、Rust 生产晋升仍 SHADOW_ONLY |

## R59 更新（2026-12-27，候选 0.58.0-rc.1 / 基线 9abec45；未部署）

本轮为候选发布前 R06 只读审计，不是生产部署验收；未连接真实账户或用户数据，未读取备份内容/真实配置，未执行生产写入、Docker 操作、提交、推送或 CI 触发。实际证据时间：生产严格 SSH 只读复核 `2026-12-27T07:10Z` 与 `2026-12-27T11:55Z`；公开无登录态浏览器基线 `2026-12-27T07:49Z`；候选补丁/合成检查为本地隔离证据。历史 `PROD-*` 状态不变；本轮新增 `R59-*` 记录。

### Coverage in R59

| Area | Status | Window / method / evidence level |
| --- | --- | --- |
| Production runtime / lineage / locks / disk / backup metadata / timers / script hashes | CHECKED | `2026-12-27T07:10Z` 与 `11:55Z` 严格 SSH 只读；当前运行 `ci-417` healthy；`ci-413` 为 `immediate_previous`，租约至 `2027-01-01T10:41:49Z`；`.deploy.lock` 不存在；磁盘约 57G 可用；最新完整备份元数据 verified_at `2026-12-25T10:40:37Z`；下一次 `docker-image-gc` `2026-12-28 04:50 CST`；无活跃 deploy/backup/gc 进程。Evidence: READ_ONLY_PROD |
| Public unauthenticated pages / PWA | CHECKED | `2026-12-27T07:49Z` 独立 fresh headless Chromium（无登录态/真实 profile）；welcome/login/signup/forgot/offline 最终 200/HTTPS；重定向 301 终点正确；桌面 1440×900 与手机 390×844 无横向溢出；同源失败 0、同源 4xx/5xx 0、page_errors 0；console errors 仅来自主动拦截未跟进的第三方；PWA manifest/service-worker/9 个 precache/3 icons 200；未提交表单/未访问私有接口/未读文章或 feeds。Evidence: PUBLIC_BROWSER_READ_ONLY |
| Health / filtered errors / worker snapshot | CHECKED（仅快照） | `2026-12-27T07:10–07:11Z` 只读：live/ready/worker/ai 200；ready database/redis ok；worker age 16.6s < max 120s；15m/60m 过滤错误计数 0；restarts 0；**不是部署后 15 分钟观察**。Evidence: READ_ONLY_PROD |
| Candidate version sync / fast backup patch / docs | CHECKED（静态/隔离） | 六处活跃版本值 + fast-backup 补丁合并到隔离导出；导出 tree `2c6e2babce386fd7d655b6b3382a6cb1d14aba19`；相对基线仅 6 文件变化、0 新增/删除；68 个迁移文件一致；未提交/未推送。Evidence: STATIC / SYNTHETIC_LOCAL |
| UI candidate / UI binary diff | CHECKED（本地候选）/ PARTIAL（独立验收并行） | UI 负责人交付 `runs/rc1-ui/candidate.diff`（sha256 `27c4a323…`，11 文件白名单）；本地候选留证：浏览器检查 **28/28**、Django **40 tests OK**、真实 **200% zoom**（effective 720px，More/grid 可达，无溢出）；证据 `runs/rc1-ui/evidence/verify-candidate.json`/`django-tests.log`；独立验收并行未完成；非生产。Evidence: SYNTHETIC_LOCAL / NOT_RUN（独立验收） |
| Production candidate deploy / accept / tag | NOT_RUN | 无候选 commit/push/CI/release-image；无生产写入；按约束无生产登录不得 accept、不得打标签；未创建保护容器。Evidence: NOT_RUN |
| CI / release-image exact candidate | NOT_RUN | 远端/本地无 `r59/release-0.58`、`v0.58.0`、`v0.58.0-rc.1`；远端 `main` 仍 `9abec45…`；无候选 artifact。Evidence: READ_ONLY_GITHUB / NOT_RUN |
| Authenticated smoke / account flows | NOT_RUN | 政策要求 authenticated smoke；当前约束不使用真实账户/生产登录；本地合成夹具不等同生产认证验证；不得据此标 `PRODUCTION_VERIFIED` / `STABLE_RELEASED`。Evidence: NOT_RUN |
| XSS/SSRF review, token-rotation auth recovery, production rollback drill | NOT_RUN / UNVERIFIED | 仅有既有合成 hardening/rollback 测试；无生产回滚演练或本轮认证恢复证据。Evidence: NOT_RUN / SYNTHETIC_LOCAL |
| Resource before/peak/after for candidate | PARTIAL | RC1 本地候选：before available 3467 MiB（`2026-12-27T12:16:34Z`，pre-start 未捕获）、after-tests 2619 MiB（`13:42:00Z`，OOMKilled=false）、after-cleanup 3356 MiB（`13:44:50Z`，lock free `13:49:34Z`）；**历史 peak 未单独采样（留空）**；另有既有本地 synthetic mail-test before/after；生产候选发布运行 before/peak/after 留空待首发组本轮数据。Evidence: LOCAL_RESOURCE_LOG / NOT_RUN |
| Production fault injection | N/A | 明确不在本轮范围。Evidence: NOT_RUN |

### R59 findings

- `R59-001` **提前上线必须证明 ci-413 保护实际生效** — 状态 OPEN（PRE-DEPLOY GATE）；置信度 CONFIRMED。证据等级：READ_ONLY_PROD + SYNTHETIC_LOCAL。当前 `ci-413` 仅靠 `.deploy-state previous_tag` 与“最新 2 个”保护；`docker-image-gc` 下一次 `2026-12-28 04:50 CST`；租约至 `2027-01-01T10:41:49Z`；若提前部署更新 `.deploy-state`，在条件满足时下一次 GC 可能删除 ci-413（非必然，取决于实际 state/容器/镜像排序/元数据可读性）。提前上线不得默认等元旦，但**首次生产 push 前即须落实并验证保护实际生效**（如经批准并验证的停止占位容器被 `docker ps -a` 与 GC 识别；本轮未创建/未执行）；保护未落实/未验证前不得进行首次生产 push 或切换。
- `R59-002` **基线 `release.sh push` 不会自动拒绝同名异 ID** — 状态 OPEN（PRE-DEPLOY GATE）；置信度 CONFIRMED。证据等级：STATIC + SYNTHETIC_LOCAL。基线 `9abec45` 的 `deploy/release.sh` push 路径没有“远端同名 tag 已指向不同 image ID 即拒绝”的自动守卫；候选导出保留该基线行为。部署必须显式比对本地/远端完整 image ID、`RUNTIME_COMMIT`、`APP_VERSION`，并在 push 后、deploy 前再次核对；不得假设 push 会自动拒绝。
- `R59-003` **候选部署前新全备尚未产生** — 状态 OPEN；置信度 CONFIRMED。证据等级：READ_ONLY_PROD + STATIC。现有最新完整备份元数据属于当前 `ci-417` 基线（verified_at `2026-12-25T10:40:37Z`），不是新候选部署前全备；`release.sh deploy` 的严格 full backup 门禁（容量门禁 + PostgreSQL/Redis/media + `.verified`）必须在新候选切换前通过；未读取备份内容。
- `R59-004` **新版切换后的回滚目标与 LKG** — 状态 OPEN（GATE）；置信度 CONFIRMED。证据等级：READ_ONLY_PROD + STATIC + SYNTHETIC_LOCAL。当前 `last_known_good` 是运行中的 `ci-417`；**新版切换后如需回滚，必须显式传入完整 tag `9abec4521ecede5f16e7c069a2b3382e8fd0bb9b-ci-417`，并验证完整镜像 ID `sha256:daf69858d7ebf212b8fd99fd254b9668c95480fa9498027980d4bb08dd06872d`、schema/兼容性及严格新全备**；不得依赖默认 rollback。`ci-413` 仅是切换前的历史保留点（`immediate_previous`，租约至 `2027-01-01T10:41:49Z`），本轮不得作为默认或计划回滚目标，不提供回滚到 ci-413 的操作指令。候选导出无迁移变化（68 个迁移文件一致）；`release.sh pointer-check` 必须解析 JSON 的 `ok`/`dangling`/`issues`/`warnings`/`repair`，不能只看退出码。
- `R59-005` **认证 smoke 与生产验证门禁未覆盖** — 状态 OPEN/UNVERIFIED；置信度 CONFIRMED（缺口）。证据等级：NOT_RUN。按政策 `docs/RELEASE_POLICY.md` 需要 authenticated smoke；当前约束无生产登录、无真实账户；本地合成夹具仅证明账户流程的本地行为，不能替代生产认证验证；因此本轮不得执行 `accept`、不得创建稳定 tag/GitHub Release，也不得标记 `PRODUCTION_VERIFIED`/`STABLE_RELEASED`。
- `R59-006` **资源 before/peak/after 记录不完整** — 状态 PARTIAL；置信度 CONFIRMED。证据等级：LOCAL_RESOURCE_LOG / NOT_RUN。RC1 本地候选实际留证：before available **3467 MiB**（`2026-12-27T12:16:34Z`，pre-start 未捕获）、after-tests **2619 MiB**（`13:42:00Z`，swap 2047/2047，OOMKilled=false）、after-cleanup **3356 MiB**（`13:44:50Z`，lock free `13:49:34Z`）；**历史 peak 未单独采样（留空）**；候选生产发布运行 before/peak/after 留空待首发组本轮数据，不编造。另有既有本地 synthetic mail-test before/after 内存/磁盘记录（无 peak）。
- `R59-007` **候选分支/提交/CI/artifact 尚未产生** — 状态 OPEN；置信度 CONFIRMED。证据等级：READ_ONLY_GITHUB / LOCAL_GIT。远端/本地无 `r59/release-0.58`、无 `v0.58.0`/`v0.58.0-rc.1`；`v0.57.0` 禁移动；本地工作树混合且 `staged=0`；候选需由隔离导出 + 已交付补丁 + 待交付 UI binary diff 组装，经 PR/分支 CI 后核对合并后实际 `main` SHA 的 CI 与 release-image。

### R59 evidence / unverified

- 证据来源（本地只读/隔离，不含生产地址、账号、敏感信息或私有数据）：`runs/release-prep/prod-recheck-20261227.txt`、`prod-health-recheck-20261227.txt`、`prod-placeholder-eval-20261227.txt`、`prod-quick-preflight-20261227b.txt`、`prod-maintenance-schedule.txt`、`prod-docker-image-gc-unit.txt`、`prod-docker-image-gc-script-full.txt`、`prod-lineage-current.txt`；`runs/release-prep/browser-baseline/`；`runs/release-prep/gc-retention-test/`；`runs/release-prep/rc1-version-bump/`；`runs/release-prep-fast-20261227073452/RESULTS.md`；`runs/release-hardening-20261227062655-2cbd25/RESULTS.md`；`runs/final-merge-9abec452-0.58.0-rc.1-20261227/`；`runs/r59-ui-audit/CHECKPOINT.md`。
- 未验证/未执行：候选 commit/push/PR/CI、合并后实际 `main` SHA 的 CI 与 release-image artifact、候选全备、生产受控部署、15 分钟部署后观察、生产认证 smoke/accept、annotated tag/GitHub Release、生产回滚演练、XSS/SSRF 审查、token rotation 认证恢复、候选资源 before/peak/after。
