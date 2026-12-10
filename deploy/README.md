# Deploying newsblur

The application code is **baked into the image**. Nothing under `/srv/newsblur` is
bind-mounted into the web container except host state: `logs/` and
`newsblur_web/local_settings.py`. A deploy is therefore "load an image, point
`RSSNEWS_IMAGE` at it, `up -d`" — and a rollback is the same operation with the old tag.

## Files

| Path | Role |
| --- | --- |
| `docker/newsblur_base_image.Dockerfile` | Python 3.13 + `requirements.lock` + esbuild → `newsblur/newsblur_python3:latest` |
| `docker/app.Dockerfile` | code + front-end bundle + `collectstatic` on top of the base → `rssnews/web:<tag>` |
| `docker/app.Dockerfile.dockerignore` | keeps `.env`, `logs/`, `docker/volumes/`, `local_settings.py` out of the image |
| `deploy/docker-compose.prod.yml` | the stack that runs on the server (installed there as `docker-compose.yml`) |
| `deploy/release.sh` | build / push / deploy / rollback / status |

## Local development

```bash
cd repo
docker compose up -d              # dev mode: code bind-mounted, settings.py, autoreload
docker exec -it newsblur_web python manage.py shell
docker exec -t newsblur_web python manage.py test apps --noinput
```

The dev stack and a prod-compose smoke test both want 8080/5434/6579, so `docker compose
down` before starting the other one.

## Release

```bash
cd repo
./deploy/release.sh build                 # prints the new tag, e.g. 1919363-20261207-1013
./deploy/release.sh push  <tag>           # docker save | gzip -1 | ssh docker load
./deploy/release.sh deploy <tag>          # backup → migrate → up -d → health gate
./deploy/release.sh release               # all three in one go
./deploy/release.sh rollback              # back to the previous good tag
./deploy/release.sh status
```

`deploy` and `rollback` run the same remote program with a different `MODE`, so the lock,
backup, health gate and state bookkeeping cannot drift between them. On the server it:

1. takes an exclusive lock (`.deploy.lock`, a stale lock older than 30 min is taken over);
2. writes `pg_dump -Fc` to `/srv/backups/<tag>-<stamp>.dump.partial`, verifies it with
   `pg_restore --list`, and only then renames it and records `.last-backup`;
3. copies `.env` and the compose files to `*.bak-<stamp>`;
4. runs `migrate` with the **new** image before the running container is replaced, and
   refuses to continue when `migration_audit --check` reports an unacknowledged
   irreversible or destructive migration (override with
   `ALLOW_IRREVERSIBLE_MIGRATIONS=1`);
5. points `RSSNEWS_IMAGE` at the new tag, runs `up -d`, and waits for the Docker
   healthcheck (`/_health/live`);
6. probes `/_health/ready` (Postgres + Redis) and `/_health/worker` (Celery heartbeat,
   polled up to 180 s). Older images without those routes fall back to `/welcome`.

A backup failure aborts before anything changes. A migration failure restores `.env` and
the compose files but **does not restore the database**: new rows written since the dump
would be lost. A start or health failure points `RSSNEWS_IMAGE` back at the previous tag
and brings the old containers up.

State lives next to the compose file:

| File | Meaning |
| --- | --- |
| `.deploy-state` | `phase`, `current_tag`, `previous_tag`, `candidate_tag`, `updated_at`, `detail` |
| `.last-good-tag` | the tag that is currently serving |
| `.previous-good-tag` | the tag `rollback` returns to |
| `.last-backup` | newest verified dump |
| `.deploy-history/<tag>.json` | per-tag record with the schema hash it was deployed with |

`rollback` refuses to move to an image whose recorded schema is older than the live one,
because the old code cannot read a schema that has moved forward. Override only after
checking the migrations: `ALLOW_FORWARD_SCHEMA_ROLLBACK=1` (or
`ALLOW_UNKNOWN_SCHEMA_ROLLBACK=1` when the tag predates schema recording). It never
restores a database dump.

`deploy/ops/verify-backup.sh <dump>` restores a dump into a scratch database, compares row
counts for the core tables, and drops the scratch database. Run it after changing the
backup format.

## Host state that is *not* in the image

- `/srv/newsblur/.env` — secrets and per-host settings (600).
- `/srv/newsblur/newsblur_web/local_settings.py` — `SSRF_ALLOWED_NETWORKS = ["198.18.0.0/15"]`
  (the host resolves through a transparent proxy to fake-IP space) and the unread
  retention window. Mounted read-only; never baked in.
- `/srv/newsblur/docker/volumes/{postgres,redis}` — data.
- `/srv/newsblur/logs` — written by uid 1000.

## Ports

Only 80/443 are public (1Panel openresty). `newsblur_web` binds `127.0.0.1:8080`, postgres
`127.0.0.1:5434`, redis `127.0.0.1:6579`. Docker's DNAT bypasses the host INPUT policy, so
these bindings must never become `0.0.0.0`.
