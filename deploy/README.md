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
./deploy/release.sh rollback              # back to .last-good-tag
./deploy/release.sh status
```

`deploy` on the server: `pg_dump -Fc` into `/srv/backups/`, copies `.env` and the compose
files to `*.bak-<stamp>`, runs `migrate` with the **new** image before the running
container is replaced, then `up -d`, waits for `healthy`, and probes
`127.0.0.1:8080/welcome` with the production `Host` header. Any failure restores the
previous `RSSNEWS_IMAGE` and brings the old containers back.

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
