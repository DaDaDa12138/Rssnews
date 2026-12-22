# syntax=docker/dockerfile:1.4
#
# Two stages, because the image that runs the reader needs none of the toolchain
# that builds it. Every dependency ships a manylinux wheel, so the runtime stage
# drops build-essential, libpq-dev, libxml2-dev, libxslt1-dev, libjpeg-dev,
# zlib1g-dev and libffi-dev along with the uv installer.

FROM      python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS builder
WORKDIR   /srv/newsblur

RUN set -ex \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        build-essential \
        libpq-dev \
        libjpeg-dev \
        zlib1g-dev \
        libxml2-dev \
        libxslt1-dev \
        libffi-dev \
    && rm -rf /var/lib/apt/lists/*

# Install uv from the official release archive with a fixed version and
# checksum (the installer script is version-pinned, but the archive hash is the
# artifact that actually enters the build).
ARG UV_VERSION=0.14.0
ARG UV_SHA256=5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9
RUN set -ex \
    && curl -fsSL "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/uv-x86_64-unknown-linux-gnu.tar.gz" -o /tmp/uv.tar.gz \
    && echo "${UV_SHA256}  /tmp/uv.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/uv.tar.gz -C /tmp \
    && install -m 0755 /tmp/uv-x86_64-unknown-linux-gnu/uv /usr/local/bin/uv \
    && install -m 0755 /tmp/uv-x86_64-unknown-linux-gnu/uvx /usr/local/bin/uvx \
    && rm -rf /tmp/uv.tar.gz /tmp/uv-x86_64-unknown-linux-gnu
ENV PATH="/usr/local/bin:${PATH}"

# Create virtual environment. It lives at a fixed path so the runtime stage can
# copy the whole tree instead of reinstalling anything.
RUN uv venv --python 3.13 /venv
ENV PATH="/venv/bin:$PATH"
ENV VIRTUAL_ENV="/venv"

# requirements.lock is generated from requirements.txt with
#   uv pip compile config/requirements.txt --universal --python-version 3.13 \
#       --generate-hashes -o config/requirements.lock
# Installing the lock with --require-hashes means a rebuild either reproduces the
# reviewed dependency set or fails, instead of quietly resolving a new release.
COPY config/requirements.txt config/requirements.lock /srv/newsblur/
RUN uv pip install --require-hashes -r requirements.lock

# Web Push. pywebpush is in requirements.txt but requirements.lock has not been
# regenerated for it yet (that needs uv pip compile over the whole tree), so it is
# installed here without hashes rather than silently unpinning everything else.
# Fold it into the lock and drop this layer once the lock is regenerated.
RUN uv pip install "pywebpush>=2.0,<3"

# esbuild minifies the reader bundle at collectstatic time. It is a single static
# binary, which keeps a Node toolchain (and node_modules) out of the runtime image.
ARG ESBUILD_VERSION=0.25.5
RUN set -ex \
    && curl -sSL "https://registry.npmjs.org/@esbuild/linux-x64/-/linux-x64-${ESBUILD_VERSION}.tgz" \
        | tar -xz -C /usr/local/bin --strip-components=2 package/bin/esbuild \
    && chmod +x /usr/local/bin/esbuild \
    && /usr/local/bin/esbuild --version


FROM      python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
WORKDIR   /srv/newsblur
ENV       PYTHONPATH=/srv/newsblur

# Only what the running processes touch: TLS roots for outbound feed fetches, curl
# for the health probes, tzdata for the configured timezone and patch because the
# supervisor applies one at boot.
RUN set -ex \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        tzdata \
        patch \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /venv /venv
COPY --from=builder /usr/local/bin/esbuild /usr/local/bin/esbuild
ENV PATH="/venv/bin:$PATH"
ENV VIRTUAL_ENV="/venv"
