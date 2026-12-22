# syntax=docker/dockerfile:1.4
#
# Application image: the reader's code, front-end bundle and collected static files
# baked in, on top of the dependency image built by newsblur_base_image.Dockerfile.
#
# The base image carries only /venv and esbuild; the code used to be bind-mounted at
# /srv/newsblur. Baking it in means a deploy is "load this image and restart", and a
# rollback is "start the previous tag" - no file copy, no chown, no collectstatic on
# the host.
#
# Build:
#   docker build -f docker/app.Dockerfile -t rssnews/web:<tag> .
# BuildKit picks up docker/app.Dockerfile.dockerignore next to this file, which keeps
# runtime state (logs, volumes, .env) out of the context while keeping media/ intact.

ARG BASE_IMAGE=newsblur/newsblur_python3:latest

# Rust feed parser: compile the small, pure parser in its own stage so the
# runtime image needs no Rust toolchain. The target directory is excluded from
# the build context; only the checked-in workspace is copied.
FROM rust:1.89-slim-bookworm@sha256:d7fc7de78bb8c1469933aeecbf801314d30d7d6e9f0578bba4cfa285bfa37fe6 AS feed-core-builder
WORKDIR /src
COPY rust/ ./rust/
RUN cargo build --release --locked --manifest-path rust/Cargo.toml --bin feed_core

FROM ${BASE_IMAGE}

ARG APP_VERSION=0.24.0-dev
ARG RUNTIME_COMMIT=unknown

WORKDIR /srv/newsblur
ENV PYTHONPATH=/srv/newsblur

# uid/gid 1000 is the runtime user compose runs as (CURRENT_UID/CURRENT_GID). The
# code goes in owned by it so gunicorn can write logs/, the pid file and the celery
# beat schedule without a chown step on the host.
COPY --chown=1000:1000 . /srv/newsblur
COPY --from=feed-core-builder /src/rust/target/release/feed_core /usr/local/bin/feed_core
RUN chmod 0755 /usr/local/bin/feed_core
# logs/ is excluded from the build context (runtime state) but Django's LOGGING
# config opens logs/newsblur.log while settings import, collectstatic included.
# The host bind-mounts its own logs/ over this one at run time.
RUN mkdir -p /srv/newsblur/logs \
    && chown 1000:1000 /srv/newsblur /srv/newsblur/logs

# Build the front end once, here, instead of at every container start:
#   * utils/build_modules.py bundles media/js/modules into media/js/build/modules.js
#   * collectstatic runs the django-pipeline compressors and writes the manifest the
#     templates read (DEBUG_ASSETS=False), so a restart is just gunicorn.
# settings_production refuses to boot without SECRET_KEY and ALLOWED_HOSTS, and its
# bundle hashes are the ones the site serves, so the build uses that profile with
# throwaway values: nothing below reads them at request time.
RUN set -eux \
    && python3 utils/build_modules.py \
    && DJANGO_SETTINGS_MODULE=newsblur_web.settings_production \
       SECRET_KEY=build-time-placeholder-not-used-at-runtime \
       ALLOWED_HOSTS=build.invalid \
       NEWSBLUR_URL=https://build.invalid \
       python3 manage.py collectstatic --noinput --verbosity 0

# Bake the real build identity into the image. The preferences/about UI reads this
# file; it contains no environment values beyond the version and commit.
RUN printf '{"app_version":"%s","runtime_commit":"%s","static_manifest_sha256":"%s"}\n' \
    "$APP_VERSION" "$RUNTIME_COMMIT" \
    "$(sha256sum /srv/newsblur/static/staticfiles.json | awk '{print $1}')" \
    > /srv/newsblur/build-info.json \
    && chown 1000:1000 /srv/newsblur/build-info.json

# Same posture the compose file asks for; the entrypoint re-checks the bundle and the
# manifest and does nothing when they are current.
ENV DJANGO_SETTINGS_MODULE=newsblur_web.settings_production
ENV APP_VERSION=${APP_VERSION}
ENV RUNTIME_COMMIT=${RUNTIME_COMMIT}

EXPOSE 8000

# gunicorn plus the Celery worker and beat, supervised in one container.
CMD ["/bin/sh", "-c", "newsblur_web/entrypoint.sh"]
