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
