#!/usr/bin/env python3
"""Local-only isolation and environment checks inside the network namespace.

Never connects to any non-loopback address and never sends an external packet.
It inspects the namespace topology, verifies the explicit environment whitelist
and pre-Django log/media/temp directories, and (in the endpoints phase) checks
the synthetic local PostgreSQL/Redis/Django loopback endpoints.
"""
import argparse
import http.client
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys

ALLOWED_ENV_KEYS = {
    "PATH", "HOME", "LANG", "LC_ALL", "PWD", "SHLVL", "_", "OLDPWD",
    "DJANGO_SETTINGS_MODULE", "R02_TEST_DB_NAME", "R02_TEST_DB_TEST_NAME",
    "R02_TEST_ENV_TOKEN", "R02_TEST_MEDIA_ROOT",
    "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_HOST", "POSTGRES_PORT",
    "REDIS_HOST", "REDIS_PORT",
    "AI_ENABLED", "PUSH_ENABLED", "TRANSLATE_ENABLED",
    "EMAIL_BACKEND", "SERVER_EMAIL", "ADMIN_EMAIL", "HELLO_EMAIL",
    "EMAIL_HOST", "EMAIL_HOST_USER", "EMAIL_HOST_PASSWORD",
    "ALLOWED_HOSTS", "SECRET_KEY", "NEWSBLUR_URL", "LOG_FILE", "LANGUAGE_CODE",
    "RC2_ASTRA_BROWSER_SEED", "RC2_ASTRA_EXPECTED_DB", "RC2_ASTRA_EXPECTED_REDIS_HOST",
    "RC2_ASTRA_EXPECTED_MEDIA_ROOT",
    "RC2_ASTRA_USERNAME", "RC2_ASTRA_PASSWORD", "RC2_ASTRA_EMAIL",
    "RC2_ASTRA_RTL_USERNAME", "RC2_ASTRA_RTL_PASSWORD", "RC2_ASTRA_RTL_EMAIL",
    "RC2_ASTRA_FEED_LIST", "RC2_ASTRA_HASHES_LIST",
    "RC2_ASTRA_FEED_MAGAZINE", "RC2_ASTRA_HASHES_MAGAZINE",
    "RC2_ASTRA_FEED_PAGINATE_OK", "RC2_ASTRA_HASHES_PAGINATE_OK",
    "RC2_ASTRA_FEED_PAGINATE_CANCEL", "RC2_ASTRA_HASHES_PAGINATE_CANCEL",
    "RC2_ASTRA_FEED_RTL", "RC2_ASTRA_HASHES_RTL",
    "RC2_ASTRA_BASE_URL", "RC2_ASTRA_EVIDENCE_DIR",
    "RC2_ASTRA_RUN_ID", "RC2_ASTRA_RUN_ATTEMPT", "RC2_ASTRA_EVENT_SHA", "RC2_ASTRA_REF",
    "RC2_ASTRA_EXPECTED_BASE", "RC2_ASTRA_EXPECTED_BASE_TREE",
    "RC2_ASTRA_STATIC_ROOT", "RC2_ASTRA_BUILD_MEDIA_ROOT", "RC2_ASTRA_MODULES_OUTPUT",
    "NODE_PATH", "CHROME_PATH", "PLAYWRIGHT_BROWSERS_PATH", "PYTHONDONTWRITEBYTECODE",
}


def path_outside(path, root):
    if not path:
        return False
    try:
        resolved = pathlib.Path(path).resolve()
    except OSError:
        return False
    return resolved != root and root not in resolved.parents


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=15)


def topology():
    ip_bin = shutil.which("ip") or "/usr/sbin/ip"
    links = run([ip_bin, "-o", "link", "show"])
    addrs = run([ip_bin, "-o", "addr", "show"])
    routes4 = run([ip_bin, "-4", "route", "show"])
    routes6 = run([ip_bin, "-6", "route", "show"])
    interfaces = []
    for line in links.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            interfaces.append(parts[1].rstrip(":"))
    addresses = []
    for line in addrs.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 4:
            addresses.append(parts[3])
    route4_lines = [x for x in routes4.stdout.splitlines() if x.strip()]
    route6_lines = [x for x in routes6.stdout.splitlines() if x.strip()]
    default_routes = [x for x in route4_lines + route6_lines if x.startswith("default")]
    non_loopback = []
    for addr in addresses:
        ip = addr.split("/")[0]
        if not (ip.startswith("127.") or ip == "::1"):
            non_loopback.append(addr)
    non_lo_interfaces = [name for name in interfaces if name != "lo"]
    checks = {
        "topology_commands_ok": all(r.returncode == 0 for r in (links, addrs, routes4, routes6)),
        "only_lo_interface": interfaces == ["lo"] and not non_lo_interfaces,
        "only_loopback_addresses": not non_loopback and len(addresses) >= 1,
        "no_default_route": not default_routes,
    }
    return {
        "interfaces": interfaces,
        "addresses": addresses,
        "ipv4_routes": route4_lines,
        "ipv6_routes": route6_lines,
        "default_routes": default_routes,
        "non_loopback_addresses": non_loopback,
        "checks": checks,
        "ok": all(checks.values()),
    }


def local_connect(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(3)
    try:
        sock.connect(("127.0.0.1", port))
        return {"ok": True, "error": ""}
    except OSError as error:
        return {"ok": False, "error": "%s: %s" % (type(error).__name__, error)}
    finally:
        sock.close()


def django_health():
    """One direct, non-redirecting loopback probe for startup and endpoint checks."""
    conn = http.client.HTTPConnection("127.0.0.1", 18090, timeout=3)
    try:
        conn.request("GET", "/_health/live", headers={"User-Agent": "Rssnews-RC2-Astra-CI/1.0"})
        response = conn.getresponse()
        # Read one byte beyond the exact live_check body to reject extra content.
        body = response.read(3)
        exact = body == b"OK" and response.length in (None, 0)
        return {"status": response.status, "body": "OK" if exact else "unexpected",
                "ok": response.status == 200 and exact}
    except (OSError, http.client.HTTPException) as error:
        return {"status": 0, "error": type(error).__name__, "ok": False}
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["preflight", "endpoints"], required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    out = pathlib.Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    env_keys = sorted(os.environ)
    unexpected_env = sorted(k for k in env_keys if k not in ALLOWED_ENV_KEYS)
    log_file = pathlib.Path(os.environ.get("LOG_FILE", ""))
    media_root = pathlib.Path(os.environ.get("R02_TEST_MEDIA_ROOT", ""))
    evidence_dir = pathlib.Path(os.environ.get("RC2_ASTRA_EVIDENCE_DIR", ""))
    project_root = pathlib.Path.cwd().resolve()
    external_paths = {
        "NODE_PATH": os.environ.get("NODE_PATH", ""),
        "CHROME_PATH": os.environ.get("CHROME_PATH", ""),
        "PLAYWRIGHT_BROWSERS_PATH": os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ""),
        "RC2_ASTRA_STATIC_ROOT": os.environ.get("RC2_ASTRA_STATIC_ROOT", ""),
        "RC2_ASTRA_BUILD_MEDIA_ROOT": os.environ.get("RC2_ASTRA_BUILD_MEDIA_ROOT", ""),
        "RC2_ASTRA_MODULES_OUTPUT": os.environ.get("RC2_ASTRA_MODULES_OUTPUT", ""),
        "RC2_ASTRA_EVIDENCE_DIR": os.environ.get("RC2_ASTRA_EVIDENCE_DIR", ""),
    }
    pg_data = pathlib.Path("/tmp/rc2-astra-pg")
    redis_dir = pathlib.Path("/tmp/rc2-astra-redis")
    media_dir_clean = (not media_root.exists()) or (media_root.is_dir() and not any(media_root.iterdir()))
    topo = topology()
    result = {
        "schema": "rc2-astra.isolation_check.v1",
        "phase": args.phase,
        "uid": os.getuid(),
        "non_root": os.getuid() != 0,
        "run_id": os.environ.get("RC2_ASTRA_RUN_ID", ""),
        "run_attempt": os.environ.get("RC2_ASTRA_RUN_ATTEMPT", ""),
        "env_keys": env_keys,
        "unexpected_env": unexpected_env,
        "env_whitelist_ok": not unexpected_env,
        "topology": topo,
        "log_file": str(log_file),
        "log_dir_exists": bool(log_file.parent) and log_file.parent.is_dir() and os.access(str(log_file.parent), os.W_OK),
        "media_root": str(media_root),
        "media_dir_exists": bool(str(media_root)) and media_root.is_dir() and os.access(str(media_root), os.W_OK),
        "evidence_dir_exists": bool(str(evidence_dir)) and evidence_dir.is_dir() and os.access(str(evidence_dir), os.W_OK),
        "project_root": str(project_root),
        "external_paths": external_paths,
        "external_paths_outside_checkout": all(path_outside(value, project_root) for value in external_paths.values()),
        "pg_data_dir_absent_or_empty": (not pg_data.exists()) or (pg_data.is_dir() and not any(pg_data.iterdir())),
        "redis_dir_absent_or_empty": (not redis_dir.exists()) or (redis_dir.is_dir() and not any(redis_dir.iterdir())),
        "media_dir_absent_or_empty": media_dir_clean,
        "allowed_endpoints": {},
        "checks": {},
    }
    checks = {
        "non_root": result["non_root"],
        "env_whitelist": result["env_whitelist_ok"],
        "topology_isolated": topo["ok"],
        "log_dir_ready_before_django": result["log_dir_exists"],
        "media_dir_ready": result["media_dir_exists"],
        "media_is_temporary": media_root.resolve() == pathlib.Path('/tmp/rc2-astra-media') and
            str(media_root) == os.environ.get('RC2_ASTRA_EXPECTED_MEDIA_ROOT'),
        "project_assets_read_only": all(
            path.exists() and os.access(path, os.R_OK) and not os.access(path, os.W_OK)
            for path in (project_root / 'media', project_root / 'media/img/icons/nouns/search.svg',
                         project_root / 'media/img/icons/nouns/layout-list.svg')),
        "evidence_dir_ready": result["evidence_dir_exists"],
        "tool_build_evidence_paths_outside_checkout": result["external_paths_outside_checkout"],
    }
    if args.phase == "preflight":
        checks.update({
            "pg_data_clean": result["pg_data_dir_absent_or_empty"],
            "redis_dir_clean": result["redis_dir_absent_or_empty"],
            "media_dir_clean": result["media_dir_absent_or_empty"],
        })
    if args.phase == "endpoints":
        for name, port in (("postgres", 5432), ("redis", 6379), ("django", 18090)):
            result["allowed_endpoints"][name] = {"host": "127.0.0.1", "port": port, **local_connect(port)}
        health = django_health()
        result["allowed_endpoints"]["django_health"] = health
        checks["django_health"] = health["ok"]
        checks["allowed_loopback_endpoints"] = all(
            result["allowed_endpoints"][name]["ok"] for name in ("postgres", "redis", "django")
        )
    result["checks"] = checks
    result["ok"] = all(checks.values())
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"phase": args.phase, "ok": result["ok"], "checks": checks}, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--startup-health"]:
        raise SystemExit(0 if django_health()["ok"] else 1)
    raise SystemExit(main())
