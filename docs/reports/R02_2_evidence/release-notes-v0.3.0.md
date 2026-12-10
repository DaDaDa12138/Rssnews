# v0.3.0 — R02.2 production release

This is the first tagged release of the Rssnews personal edition after the
R01–R02.2 hardening rounds. It is published as a **pre-release** while the
production observation window is still running.

## Highlights

- **Security**: connection-pinned SSRF transport with per-request allowances,
  gReader token signing and rotation, auth rate limiting, historical-story HTML
  sanitization, client-side title/permalink escaping, and login gates on reader
  JSON endpoints.
- **AI infrastructure**: dedicated `ai` Celery queue and worker, digest leases
  with cancel/retry, reserved/actual/unknown token budget accounting, a 50-way
  concurrency gate, cache fingerprints including provider/base URL/model
  parameters, and clickable digest citations.
- **Operations**: isolated test Compose environment with store identity checks,
  PostgreSQL + Redis + media backup/restore, task-safety cleanup after restore,
  deploy state machine with backup verification, migration audit, health gates,
  and schema-aware rollback refusal.
- **Release engineering**: CI for Django tests, migrations, compose rendering and
  deploy scenarios; semver and release policy documented in
  `docs/RELEASE_POLICY.md`.

## Compatibility notes

- `profile.0005_rotate_secret_tokens` rotates every profile `secret_token`.
  Existing gReader app passwords, private RSS URLs and the browser share
  extension must be re-authenticated or updated after upgrading.
- The production deployment was verified with PostgreSQL 18 and Redis 8. The
  image expects a reverse proxy that sets `X-Forwarded-Proto: https`.
- Health endpoints are exempt from the HTTPS redirect so container and release
  probes can use plain HTTP on the loopback interface.

## Verification

- 660 Django tests pass under the isolated test settings.
- 15 deploy-script scenarios pass; `migration_audit --check` passes.
- Production: 60 migrations, 44 feeds, 5028 stories, 2 users, 37 subscriptions;
  all four health endpoints return 200; authenticated feed/river/starred/AI
  history smoke checks pass.
- The first production attempt exercised the failure path: readiness returned
  301, the release gate rolled the image back, and the DB stayed at 60. The
  health exemption was added and the redeploy succeeded.

## Known limits

- Image-proxy URL signing is deferred; the proxy keeps its login gate and SSRF
  validation.
- A 2 vCPU / 2 GB profile is not validated; the production host is 4 vCPU /
  5.9 GB.
- AI summaries still use Gunicorn threads for the synchronous path; long digests
  use the dedicated worker.
