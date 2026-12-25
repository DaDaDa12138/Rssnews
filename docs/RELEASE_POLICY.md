# Release policy

This project is past the "local prototype" stage: releases are cut from a
tested commit, deployed with a recorded backup, and verified in production. The
project owner authorised normal continuous delivery on 2026-12-10, including
commit, push, CI, tags, GitHub Releases, image builds, production backups,
upgrades, smoke tests, and application rollback. That authorisation does not
cover destructive or history-rewriting operations.

## Round workflow

Every development round follows the same path:

1. Develop on a branch, with the isolated test profile
   (`newsblur_web.settings_test`) and the production Compose drill.
2. Run `make test-all` (Django suite, deploy-script scenarios, migration audit).
3. Review `git diff`, commit in logical units, push, and wait for GitHub Actions.
4. Decide whether the round is release-worthy. A round may be committed without
   a stable release when it is incomplete or has a breaking change.
5. Build an image from the exact release commit, record its image ID/digest, and
   deploy it through `deploy/release.sh`.
6. Take and verify a production backup before the upgrade. `release.sh` also
   takes a database dump as part of the deploy; the full backup additionally
   covers Redis and media.
7. Deploy, pass the health gate, run authenticated smoke checks, and observe the
   service for at least 15 minutes before calling the release verified.
8. Tag and publish a GitHub Release only for the commit that was actually
   deployed and verified.

## Status vocabulary

These states are distinct and must not be used interchangeably:

- `DEVELOPMENT_COMMITTED`: code is committed and pushed; CI may still be running.
- `CANDIDATE_PUBLISHED`: a pre-release tag/image exists but production has not
  been verified.
- `PRODUCTION_DEPLOYED`: the image is running in production and passed the
  health gate.
- `PRODUCTION_VERIFIED`: authenticated smoke checks and the observation window
  passed.
- `STABLE_RELEASED`: a stable tag and GitHub Release point at the verified
  commit and image.

## Versioning

The project uses semantic versioning with a pre-1.0 interpretation:

- `0.MINOR.PATCH`: `MINOR` for a release round with user-visible or operational
  changes, `PATCH` for fixes that do not change the deployment contract.
- Pre-releases use `-rc.N`.
- Tags are annotated and immutable. Never move or replace a published tag or
  image tag.

The first production-verified release is `v0.3.0` (R02.2). It is not a claim of
1.0 API stability.

## Local resource budget

A release round is also bounded by the development host:

- one temporary test Compose project, at most 8 services, aggregate memory
  at most 2 GiB or 40% of host RAM, CPU at most 50% of logical cores;
- one heavy job at a time (image build, restore drill, load test);
- at least 2 GiB RAM and 10 GiB disk free before a heavy job;
- reuse the existing test profile and scripts, keep one workspace and at most
  one temporary baseline checkout;
- clean only round-owned resources; global Docker prune commands are forbidden.

If the budget cannot be met, reduce the test scope or use CI instead of
exhausting the host. Report before/peak/after resource numbers.

`deploy/ops/resource-gate.sh test|stack|build|drill` is the executable form of
this budget; `make test`, `make build`, and `deploy/ops/test-env.sh up` call it.
A refusal is a stop signal: clean round-owned resources, use CI, or record the
check as NOT_RUN. Do not lower thresholds or stop another project.

## Gates

A production deployment requires:

- a clean, pushed release commit and an image built from it;
- green CI on that commit;
- the full migration chain verified from the production baseline;
- a verified PostgreSQL + Redis + media backup;
- a tested application rollback path that does not restore an old database over
  new data;
- no known exploitable XSS or SSRF path in the production request flow;
- a confirmed recovery path for user authentication after token rotation.

Security, data, migration, and production-configuration gates may not be marked
PASS on partial evidence. Non-blocking enhancements may be deferred with a
written rationale.

## Rollback rules

- Prefer a forward fix. Roll back the application image only when the previous
  image is schema-compatible.
- Automatic failure recovery and manual rollback call the same
  `rollback_is_compatible()` decision. The automatic path refuses any changed or
  unreadable migration state; it never restarts an old image just because the
  container starts.
- Never restore an old database snapshot over data written after the upgrade
  unless the owner explicitly accepts the data loss.
- A schema-ahead rollback requires `ROLLBACK_REASON` plus an explicit
  `ALLOW_FORWARD_SCHEMA_ROLLBACK=1`; unknown state requires
  `ALLOW_UNKNOWN_SCHEMA_ROLLBACK=1`. Neither flag is a default.
- The `profile.0005_rotate_secret_tokens` migration is irreversible by design.
  Rolling back to an image that predates it can re-enable old gReader tokens.
  Treat that as a security regression, not a safe rollback; the gate refuses it
  even with the forward flag.
- A failed automatic recovery must be recorded as `*_rollback_refused`, not
  `rolled_back`, and the old image must not be reported as running.
- Restore cleanup (`restore_after_backup`) must run before workers start so old
  notifications and AI tasks are not replayed.

## Production operations

- Use only the existing SSH alias and host recorded in the deployment notes.
- Read-only preflight first; never widen firewall or public exposure without
  explicit approval.
- Do not run destructive fault injection, load attacks, or XSS tests against
  production.
- Do not print secrets, real feed URLs, article contents, or full environment
  files in reports.
- Production smoke tests must not mark user stories read, change subscriptions,
  or train classifiers. Temporary sessions, if used, are deleted immediately.

## Known compatibility notes

- `profile.0005` rotates every profile `secret_token`. Existing gReader logins,
  private RSS URLs, and share-extension tokens must be re-authorised or
  regenerated after the upgrade. Passwords are not changed.
- The production host resolves through a fake-IP proxy (`198.18.0.0/15`), so
  `local_settings.py` must keep `SSRF_ALLOWED_NETWORKS = ["198.18.0.0/15"]`.
  The pinned transport refuses environment proxies; a host that requires an
  explicit proxy needs one of the documented SSRF opt-outs and a review.


## R05 additions

- `deploy/ops/heavy-lock.sh` serializes image builds, deploys and test stacks with
  `flock`; a second heavy command exits 75 instead of running concurrently. The
  resource gate is a preflight check, not a cgroup quota.
- `deploy/release.sh` sends `deploy/remote-release.sh` over stdin with positional
  arguments. Do not reintroduce an unquoted heredoc; comments containing backticks
  would be expanded locally.
- Pending migration JSON is parsed strictly. Missing/invalid `pending_count` or
  `unacknowledged_count` aborts before migrate; never default to zero.
- Recovery verifies the running image ID, not only the mutable tag.
- `/_health/ai` returning `restart_required` is a capability state, not a worker
  success. Do not enable a paid provider or change owner AI settings to make the
  endpoint green.


## R06 production audit gate

A release is not ready until the round's bounded production audit is recorded in
`docs/AUDIT_FINDINGS.md` and the R06 report. The audit must state CHECKED,
PARTIAL, NOT_CHECKED or N/A per area, the observation window, and whether a
finding is CONFIRMED, SUSPECTED or UNVERIFIED. Health 200 alone is not coverage.

## R07 AI production authorization

The owner has authorized production AI enablement and substantial real testing
against the existing legitimate provider/account, without per-call approval.
This is not unlimited spending:

- Keep positive daily/monthly token budgets and a positive concurrency limit.
- Do not buy a new paid plan, top up, switch to an unknown provider, or create a
  new paid service without a new owner decision.
- Record actual, estimated and UNKNOWN usage separately. Never report an
  unknown currency cost as free.
- Do not run unbounded retries, repeated identical generations, large parallel
  digests, or production load tests.
- Protect API keys, private feeds, article bodies and user data.
- Stop expanding real calls if provider errors, budget anomalies, queue growth,
  OOM, or core RSS degradation appear.

Every round must still perform a bounded read-only production audit even when
the change is small. A real AI feature test is not proven by a health endpoint,
a mock, one HTTP 200, or a single `done` task. Use the R07 gates
`R07-LIVE`, `R07-LIVE-FEATURES`, `R07-QUALITY`, `R07-COST`, `R07-RETRIEVAL`,
`R07-LEASE`, `R07-CITATION`, `R07-CACHE`, `R07-OBSERVE`; mark `PARTIAL` or
`NOT_RUN` honestly.

## R07 release sequence

1. Bounded production audit and findings register update.
2. Pre-enable fixes: budget, concurrency, retrieval, sent manifest, cache,
   citations, lease.
3. Targeted tests, full regression, CI.
4. Commit, PR, merge, exact image build.
5. Full backup and restore verification.
6. Deploy, then enable AI in the deployment environment and recreate the
   container; a restart alone may not reload env.
7. Verify health, separate AI worker, provider, and real features.
8. Re-audit logs, queues, data, resources and RSS impact.
9. Tag/release only after the deployed image is verified.

Do not use production fault injection. SIGKILL/Redis failure/lease takeover
drills belong in an isolated environment or CI. Never restore an old database
over newer real data, force-push, or delete real user data/backups.

## R08 scheduled brief gates

Use `R08-AUDIT`, `R08-SCHEDULE`, `R08-INCREMENTAL`, `R08-LIFECYCLE`,
`R08-NOTIFICATION`, `R08-UI`, `R08-AI-LIVE`, `R08-RESOURCE`, `R08-CORE`,
`R08-OBSERVE`. A preview is not a run; a manual run is not proof that the Beat
dispatcher works. Record both, plus worker consumption, notification URL and
brief-page status. The default is paused; do not silently enable a schedule.
Do not call a 20-minute log window a 24-hour observation. Notification
retention and English action labels remain open.

## R09 UI and reliability gates

Use `R09-AUDIT`, `R09-FEATURE-MATRIX`, `R09-UI`, `R09-RESPONSIVE`,
`R09-I18N`, `R09-BRIEFS`, `R09-NOTIFICATIONS`, `R09-AI-ROUTING`,
`R09-SENT-MANIFEST`, `R09-NATURAL-BEAT`, `R09-RELEASE`.

A screenshot set is evidence only when the index records path, viewport,
language, theme and fixture provenance. Do not mix synthetic content into a
production claim. The production browser flow may use a temporary account for
schedule/notification/AI verification, but the account and all generated rows
must be deleted and the baseline counts restored.

For briefs, verify the list/editor split, daily weekday hidden, advanced
options collapsed, feed/folder/topic selectors, preview (no model call), run
history, notification and brief page. A modal whose action buttons are outside
the visible dialog is a failure, not a cosmetic issue.

For AI reliability, verify `TaskAIDigest` queue `ai`, explicit `refresh`
semantics, distinct `ai-brief`/`ai-brief-page` routes, and `options.sent` on a
normal digest. A real Beat occurrence is required in addition to a manual run;
record the scheduled time, run creation, completion, digest, notification URL
and token delta.

Versioning follows the pre-1.0 policy: R09 is `v0.10.0` (user-visible UI and
operational changes), not `v1.0.0`. Tag only the deployed and verified commit.
PROD-028 (no automatic subquota), accessibility/360px/200% zoom and the first
production retention run remain open/PARTIAL and must not be reported as solved.

## R57 lineage pointers, storage classification and nightly runtime identity

- `.deploy-lineage.json` is the only acceptance authority. `.last-good-tag` and
  `.previous-good-tag` are legacy compatibility hints: they are never read as
  acceptance evidence, and a missing/stale compat file must not hide
  `last_known_good` in lineage.
- `accept` validates the target it is about to record in `.previous-good-tag`
  before writing: the image must exist locally, carry a complete identity
  (`RUNTIME_COMMIT`/`APP_VERSION`), and not be rejected or retired in lineage.
  When validation fails the pointer is removed (never written dangling), a
  `previous_pointer_skipped` event with the reason is appended to the lineage, and
  the command prints `previous-good pointer not written for <tag>: <reason>`.
  Rejected and retired tags are refused because storage maintenance may delete
  their images while the tag is still on disk.
- `deploy/release.sh pointer-check` is the read-only diagnostic (no lock, no scp,
  no writes, exit 0 with a JSON verdict). It reports `current_runtime`,
  `last_known_good`, `immediate_previous` (including an expired lease) and both
  compat pointers, with `ok`, `dangling`, `issues`, `warnings` and `repair`.
  `ok` is false when a lineage pointer or compat file cannot resolve to a usable
  local image; a valid image whose tag differs from lineage is a warning, not a
  failure. Production diagnosis and repair are read-only from the lead's side:
  run `./deploy/release.sh pointer-check`, then either let the next verified
  `accept` rewrite the pointer or remove the legacy file
  (`rm -f /srv/newsblur/.previous-good-tag`) — never hand-edit
  `.deploy-lineage.json`. Restoring or retagging the missing image is the only
  way to keep the pointer valid.
- `deploy/ops/storage-maintenance.py --json` classifies each full backup on two
  independent, non-overlapping axes: quality (`verified`, `legacy_valid`,
  `unverified`, `failed`, `unknown`) and retention (`protected`, `retained`,
  `deleted`). Each axis is a partition of `full_backups.total`; `summary` fields
  are derived from the classification, never from `full_backups.keep`.
  `summary.full_verified` is the count of hash-bound verified snapshots only
  (legacy v3 snapshots stay in `full_legacy_valid` and never satisfy the verified
  floor); `summary.full_keep` counts usable fulls only and kept failed samples are
  reported separately in `summary.full_failed_kept` / `failed_backups.keep`. The
  R56 report's `full_verified=6` was the keep count, not the verified count (3) —
  reports must cite `summary.full_verified` and the quality partition.
- `deploy/ops/newsblur-backup.py` fills `runtime_commit` from `RUNTIME_COMMIT` when
  the environment provides it; otherwise it runs
  `docker exec $WEB_CONTAINER printenv RUNTIME_COMMIT` against the running web
  container; otherwise it records the literal string `UNKNOWN`. The sidecar also
  records `runtime_commit_source` (`env`, `container`, `unavailable`, `empty`).
  A nightly report with an empty `runtime_commit` is a defect; `UNKNOWN` is an
  explicit statement that neither source answered.
