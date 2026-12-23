#!/usr/bin/env python3
"""Derive Redis backup metrics from the frozen RDB, not from live Redis.

The backup and verification paths both need the same numbers.  A scratch Redis
loads the RDB and this helper reports key counts, durable/TTL split, the exact
members of read-state sets, and absolute TTL deadlines.  That makes a manifest
describe the snapshot instead of whatever happened in the live server while the
snapshot was written.

R52 adds two things R51 could not prove: read-state sets are compared by their
real members (not just cardinality), and TTL keys are compared by deadline so a
legitimately expired key is distinguishable from arbitrary data loss.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

DBS = range(16)


def run(cmd, **kwargs):
    return subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)


def redis_cli(container, db, *args, input_bytes=None):
    cmd = ["docker", "exec", "-i", container, "redis-cli", "-n", str(db), "--raw", *args]
    return run(cmd, input=input_bytes).stdout


def quote_key(key: bytes) -> str:
    # redis-cli parses \\xHH escapes inside a double-quoted argument.  Escaping
    # every byte keeps spaces, quotes and control characters out of the command
    # grammar while preserving the exact key name.
    return '"' + "".join("\\x%02x" % byte for byte in key) + '"'


def scan(container, db, pattern=None):
    args = ["--scan"]
    if pattern:
        args += ["--pattern", pattern]
    raw = redis_cli(container, db, *args)
    return [line.rstrip("\r") for line in raw.decode("utf-8", "surrogateescape").split("\n") if line.rstrip("\r")]


def batch(container, db, command, keys, kind=int):
    if not keys:
        return []
    payload = "".join("%s %s\n" % (command, quote_key(k)) for k in keys).encode()
    raw = redis_cli(container, db, input_bytes=payload)
    values = []
    for line in raw.decode("utf-8", "surrogateescape").splitlines():
        line = line.strip()
        if not line:
            continue
        if kind is int:
            try:
                values.append(int(line))
            except ValueError:
                raise SystemExit("unexpected redis-cli %s output: %r" % (command, line))
        else:
            values.append(line)
    if len(values) != len(keys):
        raise SystemExit("redis-cli %s returned %d values for %d keys" % (command, len(values), len(keys)))
    return values


def smembers(container, db, key):
    raw = redis_cli(container, db, "SMEMBERS", key)
    return [line for line in raw.decode("utf-8", "surrogateescape").splitlines() if line]


def metrics(container):
    dbs = []
    all_durable = []
    all_rs = []
    rs_cards = []
    rs_members = []
    ttl_records = []
    total = ttl_total = durable_total = rs_total = 0
    for db in DBS:
        keys = scan(container, db)
        keys_b = [k.encode("utf-8", "surrogateescape") for k in keys]
        expiries = batch(container, db, "PEXPIRETIME", keys_b)
        present = []
        for key, expire_at in zip(keys, expiries):
            if expire_at == -2:
                # The key expired between SCAN and PEXPIRETIME; it is not in
                # the measured snapshot and must not become a false durable key.
                continue
            present.append((key, expire_at))
        keys = [k for k, _ in present]
        durable = [k for k, expire_at in present if expire_at == -1]
        volatile = [(k, expire_at) for k, expire_at in present if expire_at >= 0]
        rs_keys = [k for k in keys if k.startswith("RS:")]
        rs_types_db = batch(container, db, "TYPE", [k.encode("utf-8", "surrogateescape") for k in rs_keys], kind=str)
        rs_set_keys = [k for k, typ in zip(rs_keys, rs_types_db) if typ == "set"]
        rs_cards_db = batch(container, db, "SCARD", [k.encode("utf-8", "surrogateescape") for k in rs_set_keys])
        rs_cards_by_key = dict(zip(rs_set_keys, rs_cards_db))
        rs_non_set = len(rs_keys) - len(rs_set_keys)
        for key in rs_set_keys:
            for member in smembers(container, db, key):
                rs_members.append((db, key, member))
        for key, expire_at in volatile:
            ttl_records.append({"db": db, "key": key, "expire_at_ms": expire_at})
        row = {
            "db": db,
            "keys": len(keys),
            "rs_keys": len(rs_keys),
            "rs_non_set": rs_non_set,
            "keys_with_ttl": len(volatile),
            "durable_keys": len(durable),
        }
        dbs.append(row)
        total += len(keys)
        ttl_total += len(volatile)
        durable_total += len(durable)
        rs_total += len(rs_keys)
        all_durable.extend((db, k) for k in durable)
        all_rs.extend((db, k) for k in rs_keys)
        rs_cards.extend((db, k, rs_cards_by_key.get(k, 0), typ) for k, typ in zip(rs_keys, rs_types_db))
    durable_digest = hashlib.sha256(
        "\n".join("%d\0%s" % (db, k) for db, k in sorted(all_durable)).encode("utf-8", "surrogateescape")
    ).hexdigest()
    rs_digest = hashlib.sha256(
        "\n".join("%d\0%s" % (db, k) for db, k in sorted(all_rs)).encode("utf-8", "surrogateescape")
    ).hexdigest()
    rs_card_digest = hashlib.sha256(
        "\n".join("%d\0%s\0%s\0%d" % (db, k, typ, card) for db, k, card, typ in sorted(rs_cards)).encode("utf-8", "surrogateescape")
    ).hexdigest()
    rs_members_digest = hashlib.sha256(
        "\n".join("%d\0%s\0%s" % (db, key, member) for db, key, member in sorted(rs_members)).encode("utf-8", "surrogateescape")
    ).hexdigest()
    ttl_records.sort(key=lambda row: (row["db"], row["key"]))
    ttl_digest = hashlib.sha256(
        "\n".join("%d\0%s\0%d" % (row["db"], row["key"], row["expire_at_ms"]) for row in ttl_records).encode("utf-8", "surrogateescape")
    ).hexdigest()
    return {
        "schema": "newsblur.redis_snapshot.v2",
        "keys_total": total,
        "rs_keys": rs_total,
        "keys_with_ttl": ttl_total,
        "durable_keys": durable_total,
        "durable_digest": durable_digest,
        "rs_digest": rs_digest,
        "rs_card_digest": rs_card_digest,
        "rs_members_digest": rs_members_digest,
        "rs_non_set": sum(row["rs_non_set"] for row in dbs),
        "ttl_digest": ttl_digest,
        "ttl_records": ttl_records,
        "dbs": dbs,
    }


def start_scratch(rdb):
    name = "rssnews-redis-metrics-%d" % os.getpid()
    tmp = tempfile.mkdtemp(prefix="rssnews-redis-metrics-")
    try:
        shutil.copyfile(rdb, os.path.join(tmp, "dump.rdb"))
        os.chmod(os.path.join(tmp, "dump.rdb"), 0o644)
        os.chmod(tmp, 0o777)
        run(["docker", "run", "-d", "--rm", "--name", name, "--network", "none",
             "-v", "%s:/data" % tmp, "redis:8", "redis-server", "--dir", "/data",
             "--dbfilename", "dump.rdb", "--save", "", "--appendonly", "no"])
        for _ in range(30):
            try:
                if run(["docker", "exec", name, "redis-cli", "ping"]).stdout.strip() == b"PONG":
                    return name, tmp
            except subprocess.CalledProcessError:
                pass
            time.sleep(1)
        logs = run(["docker", "logs", name], check=False).stderr
        raise SystemExit("restored Redis did not start: %s" % logs.decode(errors="replace"))
    except Exception:
        subprocess.run(["docker", "rm", "-f", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rdb", help="frozen RDB to load into a scratch Redis")
    parser.add_argument("--container", help="already-running Redis scratch container")
    parser.add_argument("--output", default="-", help="JSON output path, or - for stdout")
    args = parser.parse_args()
    if bool(args.rdb) == bool(args.container):
        parser.error("exactly one of --rdb or --container is required")
    name = None
    tmp = None
    try:
        if args.rdb:
            name, tmp = start_scratch(args.rdb)
            container = name
        else:
            container = args.container
        data = metrics(container)
        text = json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n"
        if args.output == "-":
            sys.stdout.write(text)
        else:
            with open(args.output, "w") as handle:
                handle.write(text)
    finally:
        if name:
            subprocess.run(["docker", "rm", "-f", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
