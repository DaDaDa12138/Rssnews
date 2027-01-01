#!/usr/bin/env python3
"""Start the image-only isolated stack aligned with release-image candidate-behavior shape.

Media isolation uses one job-owned Docker named volume (never a host bind dir):
copy image media into that volume, mount the same volume at /srv/newsblur/media
for the app container, and let Nginx /media/ proxy only to that container's
same-media http.server. Every persistent container/network/volume is created
with owner/job/role labels and its exact id/name is recorded in the job-owned
ownership ledger immediately after creation so cleanup can verify identity even
after a partial start failure.
"""

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import time

OWNER = "rssnews-image-check"
JOB_ID_RE = re.compile(r"^[0-9]+-[0-9]+$")
NET = "khimg-net"
PG = "khimg-pg"
REDIS = "khimg-redis"
WEB = "khimg-web"
NGINX = "khimg-nginx"
BASE_URL = "http://127.0.0.1:18091"
VOLUME_PREFIX = "khimg-media-"
MARKER_NAME = ".khimg-owner"


def run(cmd, check=True, input_text=None):
    result = subprocess.run(cmd, input=input_text, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and result.returncode != 0:
        raise RuntimeError("command failed (%s): %s" % (cmd[0], result.stderr.strip()[:300]))
    return result.stdout.strip()


def label_args(job_id, role):
    return [
        "--label", "khimg.owner=" + OWNER,
        "--label", "khimg.job=" + job_id,
        "--label", "khimg.role=" + role,
    ]


def write_ledger(path, job_id, resources):
    doc = {
        "schema": "kh-image-resource-ownership-v1",
        "owner": OWNER,
        "job_id": job_id,
        "containers": resources["containers"],
        "network": resources["network"],
        "volume": resources["volume"],
    }
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2) + "\n")
    os.replace(tmp, path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--image-tag", required=True)
    parser.add_argument("--evidence-dir", required=True)
    parser.add_argument("--private-dir", required=True)
    parser.add_argument("--seed-script", required=True)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--expected-commit", required=True)
    parser.add_argument("--expected-tree", required=True)
    parser.add_argument("--expected-archive-sha256", required=True)
    parser.add_argument("--expected-config-image-id", required=True)
    parser.add_argument("--expected-build-inspect-id", required=True)
    args = parser.parse_args()
    if not JOB_ID_RE.fullmatch(args.job_id):
        raise SystemExit("--job-id must be <github_run_id>-<github_run_attempt>")
    evidence_dir = pathlib.Path(args.evidence_dir)
    private_dir = pathlib.Path(args.private_dir)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    private_dir.mkdir(parents=True, exist_ok=True)
    marker = private_dir / MARKER_NAME
    if marker.exists() or marker.is_symlink():
        if marker.is_symlink() or marker.read_text().strip() != args.job_id:
            raise SystemExit("private directory ownership marker mismatch")
    else:
        marker.write_text(args.job_id + "\n")

    volume_name = VOLUME_PREFIX + args.job_id
    ledger_path = evidence_dir / "resource-ownership.json"
    resources = {"containers": {}, "network": {}, "volume": {}}
    write_ledger(ledger_path, args.job_id, resources)

    def record_container(name, role, cid):
        if not re.fullmatch(r"[0-9a-f]{64}", cid):
            raise RuntimeError("unexpected container id for %s: %r" % (name, cid))
        resources["containers"][name] = {"name": name, "id": cid, "role": role}
        write_ledger(ledger_path, args.job_id, resources)

    def create_container(name, role, options, image, command=None):
        cid = run(["docker", "create", "--name", name] + label_args(args.job_id, role) + options + [image] + (command or []))
        cid = cid.splitlines()[-1].strip()
        record_container(name, role, cid)
        run(["docker", "start", cid])
        return cid

    net_id = run(["docker", "network", "create"] + label_args(args.job_id, "net") + [NET]).splitlines()[-1].strip()
    if not re.fullmatch(r"[0-9a-f]{64}", net_id):
        raise RuntimeError("unexpected network id: %r" % net_id)
    resources["network"] = {"name": NET, "id": net_id, "role": "net"}
    write_ledger(ledger_path, args.job_id, resources)

    vol_name = run(["docker", "volume", "create"] + label_args(args.job_id, "media") + [volume_name]).splitlines()[-1].strip()
    if vol_name != volume_name:
        raise RuntimeError("unexpected volume create output: %r" % vol_name)
    resources["volume"] = {"name": volume_name, "role": "media"}
    write_ledger(ledger_path, args.job_id, resources)

    # Copy image media once into the single job-owned named volume. App MEDIA_ROOT
    # and Nginx's /media/ proxy target both consume only this isolated volume.
    run(["docker", "run", "--rm"] + label_args(args.job_id, "media-copy") + [
        "-v", volume_name + ":/mnt/media", "--entrypoint", "sh",
        args.image_tag, "-c", "cp -a /srv/newsblur/media/. /mnt/media/",
    ])

    create_container(PG, "pg", [
        "--network", NET,
        "-e", "POSTGRES_DB=newsblur_candidate", "-e", "POSTGRES_USER=newsblur",
        "-e", "POSTGRES_PASSWORD=image-check-only",
    ], "postgres:18")
    create_container(REDIS, "redis", ["--network", NET], "redis:8")
    for _ in range(40):
        if subprocess.run(["docker", "exec", PG, "pg_isready", "-U", "newsblur"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            break
        time.sleep(2)
    else:
        raise RuntimeError("postgres did not become ready")

    env = [
        "-e", "DJANGO_SETTINGS_MODULE=newsblur_web.settings_production",
        "-e", "DEBUG=False",
        "-e", "DEBUG_ASSETS=False",
        "-e", "SECRET_KEY=image-check-secret-not-for-production",
        "-e", "ALLOWED_HOSTS=127.0.0.1,localhost",
        "-e", "NEWSBLUR_URL=" + BASE_URL,
        "-e", "CSRF_TRUSTED_ORIGINS=" + BASE_URL,
        "-e", "POSTGRES_HOST=" + PG, "-e", "POSTGRES_PORT=5432",
        "-e", "POSTGRES_DB=newsblur_candidate", "-e", "POSTGRES_USER=newsblur",
        "-e", "POSTGRES_PASSWORD=image-check-only",
        "-e", "REDIS_HOST=" + REDIS, "-e", "REDIS_PORT=6379",
        "-e", "AI_ENABLED=False", "-e", "PUSH_ENABLED=False", "-e", "TRANSLATE_ENABLED=False",
        "-e", "EMAIL_BACKEND=django.core.mail.backends.locmem.EmailBackend",
        "-e", "SERVER_EMAIL=kh-regression@example.invalid",
        "-e", "ADMIN_EMAIL=kh-regression-admin@example.invalid",
        "-e", "HELLO_EMAIL=kh-regression-hello@example.invalid",
        "-e", "EMAIL_HOST=", "-e", "EMAIL_HOST_USER=", "-e", "EMAIL_HOST_PASSWORD=",
        # Keep the image default log path under the existing writable
        # /srv/newsblur/logs directory for migrate, WEB and seed (seed inherits WEB env).
        "-e", "PYTHONPATH=/srv/newsblur",
    ]
    run(["docker", "run", "--rm", "--network", NET] + label_args(args.job_id, "migrate") + env + [
        args.image_tag, "python", "manage.py", "migrate", "--noinput",
        "--settings=newsblur_web.settings_production",
    ])
    create_container(WEB, "web", ["--network", NET, "-v", volume_name + ":/srv/newsblur/media"] + env,
                     args.image_tag, [
        "gunicorn", "-c", "config/gunicorn_conf.py", "-b", "0.0.0.0:8000",
        "--workers", "1", "--threads", "2", "newsblur_web.wsgi:application",
    ])
    time.sleep(3)
    run(["docker", "exec", "-d", WEB, "python", "-m", "http.server", "18092", "--directory", "/srv/newsblur/static"])
    run(["docker", "exec", "-d", WEB, "python", "-m", "http.server", "18093", "--directory", "/srv/newsblur/media"])
    nginx_conf = """events {}
http {
  server {
    listen 80;
    location /static/ { proxy_pass http://%s:18092/; }
    location /media/ { proxy_pass http://%s:18093/; }
    location = /reader/ai/digest/stream {
      proxy_pass http://%s:8000;
      proxy_http_version 1.1;
      proxy_set_header Connection "";
      proxy_set_header Host $http_host;
      proxy_set_header X-Forwarded-Proto http;
      proxy_buffering off;
      proxy_cache off;
      proxy_read_timeout 3600s;
      gzip off;
    }
    location ~ ^/reader/ai/digest/\\d+/events$ {
      proxy_pass http://%s:8000;
      proxy_http_version 1.1;
      proxy_set_header Connection "";
      proxy_set_header Host $http_host;
      proxy_set_header X-Forwarded-Proto http;
      proxy_buffering off;
      proxy_cache off;
      proxy_read_timeout 3600s;
      gzip off;
    }
    location / {
      proxy_pass http://%s:8000;
      proxy_set_header Host $http_host;
      proxy_set_header X-Forwarded-Proto http;
    }
  }
}
""" % (WEB, WEB, WEB, WEB, WEB)
    conf_path = private_dir / "nginx.conf"
    conf_path.write_text(nginx_conf)
    create_container(NGINX, "nginx", [
        "--network", NET, "-p", "18091:80",
        "-v", str(conf_path) + ":/etc/nginx/nginx.conf:ro",
    ], "nginx:1.27")
    ready = False
    for _ in range(40):
        live = subprocess.run(["curl", "-fsS", BASE_URL + "/_health/live"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ready_resp = subprocess.run(["curl", "-fsS", BASE_URL + "/_health/ready"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if live.returncode == 0 and ready_resp.returncode == 0:
            ready = True
            break
        time.sleep(2)
    if not ready:
        raise RuntimeError("isolated image stack did not become live/ready")

    run(["docker", "exec", WEB, "mkdir", "-p", "/tmp/kh_image_check"])
    run(["docker", "cp", args.seed_script, WEB + ":/tmp/kh_image_check/seed_image_fixture.py"])
    seed_env = [
        "-e", "DJANGO_SETTINGS_MODULE=newsblur_web.settings_production",
        "-e", "KH_SEED_SYNTHETIC=1", "-e", "KH_IMAGE_ISOLATED_NETWORK=1",
        "-e", "KH_VARIANT=candidate",
        "-e", "AI_ENABLED=False", "-e", "PUSH_ENABLED=False", "-e", "TRANSLATE_ENABLED=False",
        "-e", "REDIS_PORT=6379",
    ]
    run(["docker", "exec"] + seed_env + [
        WEB, "python", "/tmp/kh_image_check/seed_image_fixture.py",
        "--variant", "candidate", "--env-file", "/tmp/kh-candidate.env",
        "--manifest", "/tmp/kh-fixture.json",
    ])
    # Read seed outputs over stdout and write as the runner user; never docker-cp
    # container-owned files into the host private directory.
    env_out = private_dir / "fixture.env"
    env_out.write_text(run(["docker", "exec", WEB, "cat", "/tmp/kh-candidate.env"]) + "\n")
    (evidence_dir / "fixture.json").write_text(run(["docker", "exec", WEB, "cat", "/tmp/kh-fixture.json"]) + "\n")
    container_image_id = run(["docker", "container", "inspect", "-f", "{{.Image}}", WEB])
    (private_dir / "container-image-id.txt").write_text(container_image_id + "\n")
    stack = {
        "schema": "kh-image-stack-v2",
        "job_id": args.job_id,
        "network": NET,
        "containers": [NGINX, WEB, PG, REDIS],
        "base_url": BASE_URL,
        "image_tag": args.image_tag,
        "container_image_id": container_image_id,
        "expected_build_inspect_id": args.expected_build_inspect_id,
        "expected_config_image_id": args.expected_config_image_id,
        "settings_module": "newsblur_web.settings_production",
        "debug": False,
        "media_root": "/srv/newsblur/media",
        "media_source": "docker_named_volume",
        "media_volume": volume_name,
        "fixture_path": "fixture.json",
        "resource_ownership_path": "resource-ownership.json",
    }
    (evidence_dir / "stack.json").write_text(json.dumps(stack, indent=2) + "\n")
    print("IMAGE_STACK_READY")
    return 0


if __name__ == "__main__":
    sys.exit(main())
