#!/usr/bin/env bash
# Build, ship and run the newsblur image on the host behind the "rssnews" ssh alias.
#
#   ./deploy/release.sh build            # base + app image, tag <sha>-<timestamp>
#   ./deploy/release.sh push  <tag>      # docker save | gzip | ssh docker load
#   ./deploy/release.sh deploy <tag>     # backup, migrate, up -d, health gate
#   ./deploy/release.sh release          # build + push + deploy, one shot
#   ./deploy/release.sh rollback         # back to the tag in .last-good-tag
#   ./deploy/release.sh status           # what runs there right now
#
# The remote keeps exactly one compose file, /srv/newsblur/docker-compose.yml, and this
# script overwrites it from deploy/docker-compose.prod.yml on every deploy, so the file
# on the server is never a hand-edited variant of what is in the repo. Everything the
# deploy touches on the host is copied to *.bak-<stamp> first, and the database is
# dumped to /srv/backups/ before the schema is migrated.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SSH_CONFIG="${SSH_CONFIG:-$REPO_ROOT/../.ssh_config}"
REMOTE="${REMOTE:-rssnews}"
REMOTE_DIR="${REMOTE_DIR:-/srv/newsblur}"
COMPOSE_FILE="docker-compose.yml"
BACKUP_DIR="${BACKUP_DIR:-/srv/backups}"
IMAGE_REPO="${IMAGE_REPO:-rssnews/web}"

log() { printf '\033[1;34m[release]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[release] %s\033[0m\n' "$*" >&2; exit 1; }

rssh() { ssh -F "$SSH_CONFIG" "$REMOTE" "$@"; }
rscp() { scp -F "$SSH_CONFIG" "$@"; }

new_tag() {
    printf '%s-%s' "$(git -C "$REPO_ROOT" rev-parse --short HEAD)" "$(date +%Y%m%d-%H%M)"
}

cmd_build() {
    local tag="${1:-$(new_tag)}"
    log "building newsblur/newsblur_python3:latest (dependency image)"
    docker build -f "$REPO_ROOT/docker/newsblur_base_image.Dockerfile" -t newsblur/newsblur_python3:latest "$REPO_ROOT"
    log "building $IMAGE_REPO:$tag (code, front-end bundle, static)"
    DOCKER_BUILDKIT=1 docker build -f "$REPO_ROOT/docker/app.Dockerfile" \
        --build-arg BASE_IMAGE=newsblur/newsblur_python3:latest \
        -t "$IMAGE_REPO:$tag" "$REPO_ROOT"
    log "built $IMAGE_REPO:$tag ($(docker image inspect -f '{{.Size}}' "$IMAGE_REPO:$tag" | awk '{printf "%.0f MB", $1/1024/1024}'))"
    printf '%s\n' "$tag"
}

cmd_push() {
    local tag="${1:?usage: release.sh push <tag>}"
    docker image inspect "$IMAGE_REPO:$tag" >/dev/null 2>&1 || die "no local image $IMAGE_REPO:$tag"
    log "shipping $IMAGE_REPO:$tag over ssh (gzip -1, ~$(docker image inspect -f '{{.Size}}' "$IMAGE_REPO:$tag" | awk '{printf "%.0f MB", $1/1024/1024}') uncompressed)"
    docker save "$IMAGE_REPO:$tag" | gzip -1 | rssh "gunzip | docker load"
    rssh "docker image inspect $IMAGE_REPO:$tag >/dev/null && echo '[remote] image present'"
}

cmd_deploy() {
    local tag="${1:?usage: release.sh deploy <tag>}"
    log "deploying $IMAGE_REPO:$tag on $REMOTE"
    rscp "$REPO_ROOT/deploy/docker-compose.prod.yml" "$REMOTE:$REMOTE_DIR/.docker-compose.yml.new"
    rssh "bash -s" <<REMOTE_SCRIPT
set -euo pipefail
cd $REMOTE_DIR
TAG="$tag"
IMAGE="$IMAGE_REPO:\$TAG"
PREV=\$(grep -E '^RSSNEWS_IMAGE=' .env 2>/dev/null | cut -d= -f2- | sed 's/.*://' || true)
echo "[remote] current tag: \${PREV:-<none, bind-mount stack>}"
docker image inspect "\$IMAGE" >/dev/null || { echo "[remote] image \$IMAGE missing"; exit 1; }

# 1. Back up everything this deploy rewrites, plus the database.
mkdir -p $BACKUP_DIR
STAMP=\$(date +%Y%m%d-%H%M%S)
docker exec newsblur_db_postgres pg_dump -U newsblur -Fc newsblur > "$BACKUP_DIR/newsblur-\$STAMP.dump"
echo "[remote] db backup: $BACKUP_DIR/newsblur-\$STAMP.dump (\$(du -h "$BACKUP_DIR/newsblur-\$STAMP.dump" | cut -f1))"
cp -a .env ".env.bak-\$STAMP"
cp -a $COMPOSE_FILE "$COMPOSE_FILE.bak-\$STAMP"
# The old stack was compose + override; an auto-loaded override would keep rewriting
# the ports/mem/env of the image-based services, so it moves out of the way.
if [ -f docker-compose.override.yml ]; then
    mv docker-compose.override.yml "docker-compose.override.yml.bak-\$STAMP"
    echo "[remote] disabled docker-compose.override.yml (kept as .bak-\$STAMP)"
fi
mv .docker-compose.yml.new $COMPOSE_FILE
echo "\$STAMP" > .last-deploy-stamp

# 2. Point compose at the new image.
if grep -qE '^RSSNEWS_IMAGE=' .env; then
    sed -i "s|^RSSNEWS_IMAGE=.*|RSSNEWS_IMAGE=\$IMAGE|" .env
else
    printf 'RSSNEWS_IMAGE=%s\n' "\$IMAGE" >> .env
fi
# The gate sends the Host header the reverse proxy would send. Derive it from
# NEWSBLUR_URL once, then keep it in .env so a redeploy never guesses.
if ! grep -qE '^HEALTHCHECK_HOST=' .env; then
    HC=\$(sed -n 's|^NEWSBLUR_URL=[a-z]*://\([^/:]*\).*|\1|p' .env | tail -1)
    printf 'HEALTHCHECK_HOST=%s\n' "\${HC:-localhost}" >> .env
fi
HC_HOST=\$(sed -n 's/^HEALTHCHECK_HOST=//p' .env | tail -1)
HC_HOST=\${HC_HOST:-localhost}
echo "[remote] RSSNEWS_IMAGE=\$IMAGE"

# 3. Schema first, with the new image, while the old container is still serving.
# < /dev/null matters: this script itself arrives on stdin, and "compose run" would
# otherwise swallow the rest of it.
docker compose -f $COMPOSE_FILE run --rm -T --no-deps --entrypoint python newsblur_web manage.py migrate --noinput < /dev/null

# 4. Swap the containers.
docker compose -f $COMPOSE_FILE up -d

# 5. Health gate: the container reports healthy and the app answers on loopback.
for i in \$(seq 1 40); do
    STATUS=\$(docker inspect -f '{{.State.Health.Status}}' newsblur_web 2>/dev/null || echo missing)
    [ "\$STATUS" = "healthy" ] && break
    sleep 3
done
echo "[remote] container health: \${STATUS:-unknown}"
# settings_production redirects plain http to https, so 301 is a healthy answer here.
CODE=\$(curl -s -o /dev/null -w '%{http_code}' -H "Host: \$HC_HOST" http://127.0.0.1:8080/welcome || true)
echo "[remote] localhost:8080 /welcome -> \$CODE (Host: \$HC_HOST)"
# Reported, not gated: an edge problem is not something a rollback can fix.
if [ "\$HC_HOST" != "localhost" ]; then
    PUBLIC=\$(curl -sk -o /dev/null -w '%{http_code}' "https://\$HC_HOST/welcome" || true)
    echo "[remote] https://\$HC_HOST/welcome -> \$PUBLIC"
fi
case "\$CODE" in 200|301|302) OK=1 ;; *) OK=0 ;; esac
if [ "\$STATUS" != "healthy" ] || [ "\$OK" != "1" ]; then
    echo "[remote] deploy failed; rolling back"
    cp -a "$COMPOSE_FILE.bak-\$STAMP" $COMPOSE_FILE
    if [ -n "\${PREV:-}" ]; then
        sed -i "s|^RSSNEWS_IMAGE=.*|RSSNEWS_IMAGE=$IMAGE_REPO:\$PREV|" .env
    else
        cp -a ".env.bak-\$STAMP" .env
        [ -f "docker-compose.override.yml.bak-\$STAMP" ] && mv "docker-compose.override.yml.bak-\$STAMP" docker-compose.override.yml
    fi
    docker compose -f $COMPOSE_FILE up -d
    exit 1
fi
echo "\$TAG" > .last-good-tag
echo "[remote] deployed \$TAG"
REMOTE_SCRIPT
    log "deployed $IMAGE_REPO:$tag"
}

cmd_rollback() {
    log "rolling back to the last good tag"
    rssh "bash -s" <<'REMOTE_SCRIPT'
set -euo pipefail
cd /srv/newsblur
TAG=$(cat .last-good-tag 2>/dev/null || true)
[ -n "$TAG" ] || { echo "[remote] no .last-good-tag"; exit 1; }
sed -i "s|^RSSNEWS_IMAGE=.*|RSSNEWS_IMAGE=rssnews/web:$TAG|" .env
docker compose -f docker-compose.yml up -d
for i in $(seq 1 40); do
    STATUS=$(docker inspect -f '{{.State.Health.Status}}' newsblur_web 2>/dev/null || echo missing)
    [ "$STATUS" = "healthy" ] && break
    sleep 3
done
echo "[remote] health: ${STATUS:-unknown}"
REMOTE_SCRIPT
}

cmd_status() {
    rssh "cd $REMOTE_DIR && grep -E '^RSSNEWS_IMAGE=' .env; docker compose -f $COMPOSE_FILE ps --format '{{.Name}}\t{{.Image}}\t{{.Status}}'; echo; docker image ls $IMAGE_REPO --format '{{.Repository}}:{{.Tag}} {{.Size}} {{.CreatedSince}}' | head -5"
}

cmd_release() {
    local tag; tag="$(cmd_build | tail -1)"
    cmd_push "$tag"
    cmd_deploy "$tag"
}

case "${1:-}" in
    build)    cmd_build "${2:-}" ;;
    push)     cmd_push "${2:-}" ;;
    deploy)   cmd_deploy "${2:-}" ;;
    release)  cmd_release ;;
    rollback) cmd_rollback ;;
    status)   cmd_status ;;
    *) sed -n '2,16p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
