# Agent and contributor notes

- Read `docs/RELEASE_POLICY.md` before committing, tagging, or deploying.
- Use the isolated test profile: `make test` or `make test-all`. The dev stack's
  `newsblur_web.settings` is not a test profile.
- Do not commit `.env`, backups, Redis dumps, media, real feed URLs, tokens, or
  production logs.
- Do not force-push or rewrite public history.
- Production changes go through `deploy/release.sh`; do not `docker compose up`
  a new image by hand on the production host.
- The full backup is PostgreSQL + Redis + media; `release.sh` only covers
  PostgreSQL. Run the full backup before a release and verify it.

## Local resource budget

Development must fit the host, not the other way around:

- Keep at least 2 GiB RAM available and at least 10 GiB disk free (and 15% of
  the volume) before a heavy test or image build.
- One temporary test Compose project at a time, at most 8 services, aggregate
  memory at most 2 GiB or 40% of host RAM, and CPU at most 50% of logical cores.
- One heavy job at a time (build, restore drill, load test, or full image
  drill); do not run them concurrently.
- Reuse `deploy/docker-compose.test.yml`, `deploy/ops/test-env.sh`, `make test`,
  and the existing `deploy/test/` scripts. Do not copy a new stack per round.
- Keep one workspace and at most one temporary baseline checkout. Remove
  round-owned containers, volumes, databases, images, and temporary fixtures
  when done; never run global prune commands.
- Record before/peak/after resource numbers in the round report.

The budget is executable, not advisory: `deploy/ops/resource-gate.sh test|stack|build|drill`
is called by `make test`, `make build`, and `deploy/ops/test-env.sh up`. A refusal
means stop and clean round-owned resources, use GitHub Actions, or mark the heavy
check NOT_RUN. Do not lower a threshold to get past it, and do not stop another
project to free memory.


## R06 production audit routine

Every round starts with a bounded, read-only production inspection through the
existing SSH alias, even when the requested change is small. Record coverage and
findings in `docs/AUDIT_FINDINGS.md` with stable `PROD-NNN` ids; do not create a
second register. Check web/PG/Redis logs, worker heartbeat and queues, feed and
event consistency, AI effective state, HTTPS headers/ports, backups and disk.
Never dump article bodies, private feed URLs, tokens or full environment values
into evidence. Production fault injection remains out of scope.


## R07 AI production rule

The owner has authorized production AI use with the existing legitimate
provider/account and bounded real business testing. Do not refuse real calls by
citing old "not authorized" language. Keep positive budgets/concurrency,
protect keys/private feeds/user data, avoid unbounded retries and duplicate
generation, and record actual vs estimated vs UNKNOWN usage. Currency cost is
UNKNOWN until the owner reconciles the provider invoice.

A release is not proven by health 200, a mock, or one live call. Record
`R07-LIVE`, `R07-LIVE-FEATURES`, `R07-QUALITY`, `R07-COST`, `R07-RETRIEVAL`,
`R07-LEASE`, `R07-CITATION`, `R07-CACHE` and `R07-OBSERVE` separately, with
evidence and remaining risk. Production fault injection remains out of scope.

## R08 scheduled brief rule

Scheduled briefs are opt-in and default paused. A due scan may create at most a
bounded number of runs, never backfill every missed occurrence, and must keep
`(schedule, occurrence_key)` idempotent. Every dispatch re-resolves current
subscriptions/folder/topic and the previous manifest; it must not reuse an old
scope or bypass budget/worker gates. Notifications are owner-scoped, and a
notification link must render persisted output without a second model call.
Do not claim a schedule is verified from a preview or a single manual run; record
manual, automatic, worker consumption, notification and brief-page evidence.
`ReaderNotification` now has a 90-day/500-row read retention task and Chinese
action labels (R09); do not claim the first production retention run has
completed until it is observed.


## R09 UI and reliability rule

The saved-search header is intentionally two-level: primary `Ask` plus a
`Tracking` menu for topics/events/briefs/alerts. Do not re-expand it into six
peer buttons. Mobile navigation must expose topics, events, AI summary, briefs
and alerts from the sheet, and every dialog action must remain visible at
390x844 without horizontal scrolling.

Briefs are a list-first flow; the editor is separate. Daily cadence hides the
weekday, source selection uses feed checkboxes and folder/topic selects, and
advanced fields stay collapsed. Notifications use localized actions, bounded
pagination and the retention task; unread rows are never deleted.

AI task routing is part of correctness: `TaskAIDigest` must stay on `queue="ai"`,
scope requests must honor explicit `refresh`, and every digest must persist the
actual `options.sent` manifest. The JSON brief endpoint (`ai-brief`) and the HTML
brief page (`ai-brief-page`) are distinct route names; do not merge them.

A preview is not a run. R09 verification requires both a manual run and a real
Beat occurrence, plus worker consumption, notification URL and brief-page
status. Record `PROD-028` as OPEN: scheduled and manual tasks still share one
global budget. Accessibility, 360px and 200% zoom remain PARTIAL/NOT_RUN.
