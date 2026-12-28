"""Deterministic probe for UserSubscription.story_hashes.

Run inside an exclusive synthetic PostgreSQL/Redis test instance on both base
and candidate trees:

    STORY_HASHES_PROBE_ISOLATED=1 \
    STORY_HASHES_PROBE_OUT=/path/probe.json \
    python manage.py test apps.reader.tests_story_hashes_probe \
        --settings=newsblur_web.settings_test

The probe refuses to run unless STORY_HASHES_PROBE_ISOLATED=1 and
settings.R02_TEST_ISOLATION is true. It checks that every exact key it may
create is absent before touching Redis; if any key already exists it aborts
without deleting it. Cleanup deletes only the exact key whitelist built from
this round's user/feed ids -- never SCAN patterns and never a pre-existing key.

Fixture: 100 feeds, 40 with manual-unread (uU) entries, 30 stories per feed
(3,000 sorted-set members). Feed ids are fixed (880001-880100) so output hashes
are comparable across the base and candidate runs.

The probe records:
  * output hashes/order/pagination/filters and manual-unread priority;
  * cache state classification from the reader_story_hashes metric log;
  * Redis command counts for the unread cache probe and the chunk pipeline;
  * cold/warm first-page and second-page latency samples.
"""

import calendar
import datetime
import hashlib
import json
import math
import os
import re
import statistics
import time
from collections import Counter
from collections.abc import Mapping
from unittest.mock import patch

import redis
from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase

from apps.reader.models import UserSubscription
from apps.rss_feeds.models import Feed

FEED_ID_BASE = 880000
FEED_COUNT = 100
STORIES_PER_FEED = 30
MANUAL_UNREAD_ORDINALS = set(range(1, 21)) | set(range(51, 71))
STORY_BASE = datetime.datetime(2026, 11, 20, 0, 0, 0)
CUTOFF = datetime.datetime(2026, 12, 5, 0, 0, 0)
AUTO_MARK_READ_CUTOFF = datetime.datetime(2026, 12, 12, 0, 0, 0)
OLD_MARK_READ = datetime.datetime(2026, 11, 1, 0, 0, 0)
DATE_FILTER_START = datetime.datetime(2026, 12, 8, 0, 0, 0)
DATE_FILTER_END = datetime.datetime(2026, 12, 15, 0, 0, 0)


def story_ts(ordinal, story_index):
    del ordinal
    return calendar.timegm((STORY_BASE + datetime.timedelta(days=story_index)).timetuple())


def story_hash(feed_id, story_index):
    return "%s:%06x" % (feed_id, story_index)


def normalize(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, tuple):
        return [normalize(item) for item in value]
    if isinstance(value, list):
        return [normalize(item) for item in value]
    if isinstance(value, dict):
        return {str(key): normalize(item) for key, item in value.items()}
    return value


def canonical_sha256(value):
    payload = json.dumps(normalize(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def latency_stats(samples_ms):
    ordered = sorted(samples_ms)
    count = len(ordered)
    return {
        "samples": count,
        "min": round(ordered[0], 3),
        "max": round(ordered[-1], 3),
        "mean": round(statistics.mean(ordered), 3),
        "p50": round(ordered[max(0, math.ceil(0.50 * count) - 1)], 3),
        "p95": round(ordered[max(0, math.ceil(0.95 * count) - 1)], 3),
    }


def _commandstat_number(value, command, field):
    if isinstance(value, bool):
        raise ValueError("commandstats %s.%s must be numeric, got bool" % (command, field))
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("commandstats %s.%s must be finite, got %r" % (command, field, value))
        return value
    if isinstance(value, str):
        raw = value.strip()
        if re.fullmatch(r"[+-]?\d+", raw):
            return int(raw)
        if re.fullmatch(r"[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?", raw):
            number = float(raw)
            if math.isfinite(number):
                return number
        raise ValueError("commandstats %s.%s is not numeric: %r" % (command, field, value))
    raise ValueError(
        "commandstats %s.%s has unsupported type %s: %r"
        % (command, field, type(value).__name__, value)
    )


def _commandstat_fields(value, command):
    if isinstance(value, Mapping):
        for field in ("calls", "usec"):
            if field not in value:
                raise ValueError(
                    "commandstats %s mapping missing required field %r: %r"
                    % (command, field, value)
                )
        return {
            "calls": _commandstat_number(value["calls"], command, "calls"),
            "usec": _commandstat_number(value["usec"], command, "usec"),
        }
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    if isinstance(value, str):
        fields = {}
        for part in value.split(","):
            part = part.strip()
            if not part:
                continue
            if "=" not in part:
                raise ValueError(
                    "commandstats %s has malformed field %r in %r" % (command, part, value)
                )
            field, raw = part.split("=", 1)
            fields[field.strip()] = raw.strip()
        for field in ("calls", "usec"):
            if field not in fields:
                raise ValueError(
                    "commandstats %s string missing required field %r: %r"
                    % (command, field, value)
                )
        return {
            "calls": _commandstat_number(fields["calls"], command, "calls"),
            "usec": _commandstat_number(fields["usec"], command, "usec"),
        }
    raise ValueError(
        "commandstats %s has unsupported value type %s: %r"
        % (command, type(value).__name__, value)
    )


def parse_commandstats(info):
    if not isinstance(info, Mapping):
        raise ValueError(
            "commandstats payload must be a mapping, got %s" % type(info).__name__
        )
    stats = {}
    for key, value in info.items():
        if isinstance(key, bytes):
            key = key.decode("utf-8", "replace")
        key_text = str(key)
        if not key_text.startswith("cmdstat_"):
            continue
        command = key_text[len("cmdstat_") :]
        stats[command] = _commandstat_fields(value, key_text)
    return stats


def commandstats_delta(before, after):
    delta = {}
    for command in sorted(set(before) | set(after)):
        # Infrastructure commands: connection PING and our own INFO snapshots.
        if command in ("info", "ping"):
            continue
        before_fields = before.get(command, {})
        after_fields = after.get(command, {})
        calls = after_fields.get("calls", 0) - before_fields.get("calls", 0)
        usec = after_fields.get("usec", 0) - before_fields.get("usec", 0)
        if calls or usec:
            delta[command] = {"calls": calls, "usec": usec}
    return delta


class RecordingPipeline:
    def __init__(self, real_pipeline, recorder):
        self._pipeline = real_pipeline
        self._recorder = recorder

    def __getattr__(self, name):
        method = getattr(self._pipeline, name)

        def wrapped(*args, **kwargs):
            self._recorder.append((name, args, kwargs))
            return method(*args, **kwargs)

        return wrapped

    def execute(self, *args, **kwargs):
        self._recorder.append(("execute", args, kwargs))
        return self._pipeline.execute(*args, **kwargs)


class RecordingRedis:
    def __init__(self, real_client):
        self._client = real_client
        self.commands = []

    def pipeline(self, *args, **kwargs):
        self.commands.append(("pipeline", args, kwargs))
        return RecordingPipeline(self._client.pipeline(*args, **kwargs), self.commands)

    def __getattr__(self, name):
        method = getattr(self._client, name)

        def wrapped(*args, **kwargs):
            self.commands.append((name, args, kwargs))
            return method(*args, **kwargs)

        return wrapped


def summarize_commands(commands):
    by_method = Counter()
    exists_uU = 0
    exists_zU = 0
    zrevrange_direct = 0
    zrevrange_uU = 0
    for command in commands:
        name = command[0]
        by_method[name] += 1
        args = command[1]
        key = args[0] if args else ""
        if name == "exists":
            if str(key).startswith("uU:"):
                exists_uU += 1
            elif str(key).startswith("zU:"):
                exists_zU += 1
        elif name == "zrevrange":
            zrevrange_direct += 1
            if str(key).startswith("uU:"):
                zrevrange_uU += 1
    return {
        "by_method": dict(sorted(by_method.items())),
        "exists_uU": exists_uU,
        "exists_zU": exists_zU,
        "zrevrange_direct": zrevrange_direct,
        "zrevrange_uU": zrevrange_uU,
        # The theoretical probe subset: uU EXISTS + zU EXISTS + uU ZREVRANGE.
        "probe_read_commands": exists_uU + exists_zU + zrevrange_direct,
    }


class Test_StoryHashesProbe(TestCase):
    maxDiff = None

    def setUp(self):
        if os.environ.get("STORY_HASHES_PROBE_ISOLATED") != "1":
            raise RuntimeError(
                "refusing to run: set STORY_HASHES_PROBE_ISOLATED=1 only on an "
                "exclusive synthetic PostgreSQL/Redis instance"
            )
        if not getattr(settings, "R02_TEST_ISOLATION", False):
            raise RuntimeError("refusing to run without settings.R02_TEST_ISOLATION")
        self.r = redis.Redis(connection_pool=settings.REDIS_STORY_HASH_POOL)
        self.user = User.objects.create_user(
            "story-hashes-probe", "story-hashes-probe@example.com", "pw"
        )
        self.feeds = {}
        for ordinal in range(1, FEED_COUNT + 1):
            feed_id = FEED_ID_BASE + ordinal
            feed = Feed.objects.create(
                id=feed_id,
                feed_address="http://story-hashes-probe-%s.example.com/feed" % ordinal,
                feed_title="Story hashes probe %s" % ordinal,
                feed_link="http://story-hashes-probe-%s.example.com/" % ordinal,
            )
            self.feeds[ordinal] = feed
            state, needs, cache_exists = self.feed_state(ordinal, "default")
            del state, cache_exists
            UserSubscription.objects.create(
                user=self.user,
                feed=feed,
                active=True,
                mark_read_date=self.mark_read_date(ordinal),
                unread_count_neutral=1,
                unread_count_positive=0,
                needs_unread_recalc=needs,
            )
        self.all_feed_ids = [FEED_ID_BASE + ordinal for ordinal in range(1, FEED_COUNT + 1)]
        self.round_keys = self.exact_fixture_keys()
        self.fixture_owned = False
        self.dbsize_initial = self.r.dbsize()
        server_info = self.r.info("server")
        self.redis_version = server_info.get("redis_version")
        if isinstance(self.redis_version, bytes):
            self.redis_version = self.redis_version.decode("utf-8", "replace")
        self._preflight_fixture_keys()

    def tearDown(self):
        if self.fixture_owned:
            self._delete_owned_fixture_keys()

    @staticmethod
    def feed_state(ordinal, mode):
        if mode == "warm":
            return "cached", False, True
        if ordinal <= 25:
            return "cached", False, True
        if ordinal <= 50:
            return "dirty", True, True
        if ordinal <= 75:
            return "missing", False, False
        return "dirty_missing", True, False

    @staticmethod
    def mark_read_date(ordinal):
        return AUTO_MARK_READ_CUTOFF if ordinal % 10 == 0 else OLD_MARK_READ

    def exact_fixture_keys(self):
        keys = {"RS:%s" % self.user.pk, "uU:%s" % self.user.pk}
        for feed_id in self.all_feed_ids:
            keys.add("zF:%s" % feed_id)
            keys.add("zU:%s:%s" % (self.user.pk, feed_id))
            keys.add("zT:%s:%s" % (self.user.pk, feed_id))
            keys.add("RS:%s:%s" % (self.user.pk, feed_id))
        for ordinal in MANUAL_UNREAD_ORDINALS:
            feed_id = FEED_ID_BASE + ordinal
            keys.add("uU:%s:%s" % (self.user.pk, feed_id))
        return sorted(keys)

    def _preflight_fixture_keys(self):
        pipeline = self.r.pipeline()
        for key in self.round_keys:
            pipeline.exists(key)
        results = pipeline.execute()
        existing = [key for key, present in zip(self.round_keys, results) if present]
        if existing:
            raise RuntimeError(
                "refusing to delete pre-existing Redis keys; use an exclusive instance: %s"
                % ", ".join(existing[:10])
            )
        self.fixture_owned = True

    def _delete_owned_fixture_keys(self):
        for start in range(0, len(self.round_keys), 500):
            self.r.delete(*self.round_keys[start : start + 500])

    def sync_db_cache_flags(self, mode):
        needs_ordinals = (
            set(range(26, 51)) | set(range(76, 101)) if mode == "default" else set()
        )
        UserSubscription.objects.filter(user=self.user).update(needs_unread_recalc=False)
        if needs_ordinals:
            UserSubscription.objects.filter(
                user=self.user,
                feed_id__in=[FEED_ID_BASE + ordinal for ordinal in needs_ordinals],
            ).update(needs_unread_recalc=True)

    def build_redis_fixture(self, mode="default"):
        self._delete_owned_fixture_keys()
        self.sync_db_cache_flags(mode)
        pipeline = self.r.pipeline()
        global_read = set()
        manual_unread_entries = {}
        for ordinal in range(1, FEED_COUNT + 1):
            feed_id = FEED_ID_BASE + ordinal
            state, needs, cache_exists = self.feed_state(ordinal, mode)
            del state, needs
            stories = {
                story_hash(feed_id, index): story_ts(ordinal, index)
                for index in range(STORIES_PER_FEED)
            }
            pipeline.zadd("zF:%s" % feed_id, stories)

            feed_read = {story_hash(feed_id, 20)}
            if ordinal % 7 == 0:
                feed_read.add(story_hash(feed_id, 24))
            if feed_read:
                pipeline.sadd("RS:%s:%s" % (self.user.pk, feed_id), *feed_read)
                global_read.update(feed_read)
            if ordinal % 5 == 0:
                global_read.add(story_hash(feed_id, 25))

            if cache_exists:
                if mode == "default" and ordinal in range(26, 51):
                    # Dirty cache: stale, contains stories that RS already marks read.
                    zU_stories = stories
                else:
                    effective_cutoff = calendar.timegm(
                        max(self.mark_read_date(ordinal), CUTOFF).timetuple()
                    )
                    zU_stories = {
                        member: score
                        for member, score in stories.items()
                        if member not in feed_read and score >= effective_cutoff
                    }
                pipeline.zadd("zU:%s:%s" % (self.user.pk, feed_id), zU_stories)
                pipeline.expire("zU:%s:%s" % (self.user.pk, feed_id), 3600)

            if ordinal in MANUAL_UNREAD_ORDINALS:
                manual = {
                    story_hash(feed_id, 2): story_ts(ordinal, 2),
                    story_hash(feed_id, 20): story_ts(ordinal, 20),
                }
                pipeline.zadd("uU:%s:%s" % (self.user.pk, feed_id), manual)
                manual_unread_entries.update(manual)

        if global_read:
            pipeline.sadd("RS:%s" % self.user.pk, *global_read)
        if manual_unread_entries:
            pipeline.zadd("uU:%s" % self.user.pk, manual_unread_entries)
        pipeline.execute()

    def call_story_hashes(self, **overrides):
        kwargs = {
            "feed_ids": self.all_feed_ids,
            "read_filter": "unread",
            "order": "newest",
            "cutoff_date": CUTOFF,
            "offset": 0,
            "limit": 10000,
        }
        kwargs.update(overrides)
        return UserSubscription.story_hashes(self.user.pk, **kwargs)

    def capture_scenario(self, label, mode="default", **overrides):
        self.build_redis_fixture(mode)
        output = normalize(self.call_story_hashes(**overrides))
        if isinstance(output, list):
            count = len(output)
            sample_first = output[:5]
            sample_last = output[-5:]
        else:
            count = len(output)
            sample_first = []
            sample_last = []
        return {
            "label": label,
            "count": count,
            "sha256": canonical_sha256(output),
            "sample_first": sample_first,
            "sample_last": sample_last,
        }

    def capture_manual_unread_priority(self):
        self.build_redis_fixture("default")
        probe_hashes = []
        for ordinal in (1, 5, 7, 50, 51):
            feed_id = FEED_ID_BASE + ordinal
            for index in (2, 20, 21, 24, 25, 27):
                probe_hashes.append(story_hash(feed_id, index))
        output = normalize(
            UserSubscription.unread_story_hashes_for_story_hashes(
                self.user.pk, probe_hashes, cutoff_date=CUTOFF
            )
        )
        return {
            "label": "manual_unread_priority",
            "input_count": len(probe_hashes),
            "count": len(output),
            "sha256": canonical_sha256(output),
            "hashes": output,
        }

    def capture_metrics(self):
        self.build_redis_fixture("default")
        with patch("apps.reader.models.logging.info") as log_info:
            self.call_story_hashes(limit=10000)
        messages = []
        for call in log_info.call_args_list:
            if call.args and "reader_story_hashes" in str(call.args[0]):
                messages.append(str(call.args[0]))
        parsed = None
        if messages:
            fields = dict(re.findall(r"([A-Za-z_]+)=([^\s]+)", messages[-1]))
            parsed = fields
        return {"messages": messages, "parsed": parsed}

    def measure_commands(self, label, mode="default", **overrides):
        self.build_redis_fixture(mode)
        real_client = redis.Redis(connection_pool=settings.REDIS_STORY_HASH_POOL)
        before_stats = parse_commandstats(real_client.info("commandstats"))
        recording = RecordingRedis(real_client)
        with patch("apps.reader.models.redis.Redis", return_value=recording):
            output = self.call_story_hashes(**overrides)
        after_stats = parse_commandstats(real_client.info("commandstats"))
        return {
            "label": label,
            "output_count": len(output),
            "output_sha256": canonical_sha256(output),
            "call_layer_commands": summarize_commands(recording.commands),
            "server_commandstats": commandstats_delta(before_stats, after_stats),
        }

    def measure_manual_priority_commands(self):
        self.build_redis_fixture("default")
        probe_hashes = []
        for ordinal in (1, 5, 7, 50, 51):
            feed_id = FEED_ID_BASE + ordinal
            for index in (2, 20, 21, 24, 25, 27):
                probe_hashes.append(story_hash(feed_id, index))
        real_client = redis.Redis(connection_pool=settings.REDIS_STORY_HASH_POOL)
        before_stats = parse_commandstats(real_client.info("commandstats"))
        recording = RecordingRedis(real_client)
        with patch("apps.reader.models.redis.Redis", return_value=recording):
            output = UserSubscription.unread_story_hashes_for_story_hashes(
                self.user.pk, probe_hashes, cutoff_date=CUTOFF
            )
        after_stats = parse_commandstats(real_client.info("commandstats"))
        return {
            "label": "manual_unread_priority",
            "output_count": len(output),
            "output_sha256": canonical_sha256(output),
            "call_layer_commands": summarize_commands(recording.commands),
            "server_commandstats": commandstats_delta(before_stats, after_stats),
        }

    def timed_call(self, **overrides):
        started = time.perf_counter()
        output = self.call_story_hashes(**overrides)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return elapsed_ms, len(output)

    def measure_cold_latency(self, label, offset, samples=20):
        samples_ms = []
        for _ in range(samples):
            self.build_redis_fixture("default")
            elapsed_ms, _ = self.timed_call(offset=offset, limit=10)
            samples_ms.append(elapsed_ms)
        return {"label": label, "offset": offset, "limit": 10, "latency_ms": latency_stats(samples_ms)}

    def measure_warm_latency(self, label, offset, samples=60):
        self.build_redis_fixture("warm")
        self.call_story_hashes(offset=0, limit=10)  # warm the cache once
        samples_ms = []
        for _ in range(samples):
            elapsed_ms, _ = self.timed_call(offset=offset, limit=10)
            samples_ms.append(elapsed_ms)
        return {"label": label, "offset": offset, "limit": 10, "latency_ms": latency_stats(samples_ms)}

    def run_probe(self):
        scenarios = []
        for label, overrides in (
            ("unread_newest_full", {"order": "newest", "limit": 10000}),
            ("unread_oldest_full", {"order": "oldest", "limit": 10000}),
            ("unread_group_by_feed", {"group_by_feed": True, "limit": 10000}),
            ("unread_include_timestamps", {"include_timestamps": True, "limit": 10000}),
            ("unread_page1", {"offset": 0, "limit": 5}),
            ("unread_page2", {"offset": 5, "limit": 5}),
            ("unread_page3", {"offset": 10, "limit": 5}),
            (
                "unread_date_filter",
                {
                    "date_filter_start": DATE_FILTER_START,
                    "date_filter_end": DATE_FILTER_END,
                    "limit": 10000,
                },
            ),
            (
                "unread_auto_mark_read_only",
                {
                    "feed_ids": [
                        FEED_ID_BASE + ordinal
                        for ordinal in range(1, FEED_COUNT + 1)
                        if ordinal % 10 == 0
                    ],
                    "limit": 10000,
                },
            ),
            ("all_newest_full", {"read_filter": "all", "order": "newest", "limit": 10000}),
            ("all_oldest_full", {"read_filter": "all", "order": "oldest", "limit": 10000}),
            (
                "all_date_filter",
                {
                    "read_filter": "all",
                    "date_filter_start": DATE_FILTER_START,
                    "date_filter_end": DATE_FILTER_END,
                    "limit": 10000,
                },
            ),
            ("all_page2", {"read_filter": "all", "offset": 10, "limit": 10}),
        ):
            scenarios.append(self.capture_scenario(label, **overrides))

        commands = [
            self.measure_commands("unread_cold_first_page", offset=0, limit=10),
            self.measure_commands("unread_cold_full", limit=10000),
            self.measure_commands("unread_warm_first_page", mode="warm", offset=0, limit=10),
            self.measure_commands("unread_warm_page2", mode="warm", offset=10, limit=10),
            self.measure_manual_priority_commands(),
        ]

        latency = {
            "cold_first_page": self.measure_cold_latency("cold_first_page", offset=0, samples=20),
            "cold_page2": self.measure_cold_latency("cold_page2", offset=10, samples=20),
            "warm_first_page": self.measure_warm_latency("warm_first_page", offset=0, samples=60),
            "warm_page2": self.measure_warm_latency("warm_page2", offset=10, samples=60),
        }

        return {
            "probe": "story_hashes_opt_v1",
            "fixture": {
                "feeds": FEED_COUNT,
                "manual_unread_feeds": len(MANUAL_UNREAD_ORDINALS),
                "stories_per_feed": STORIES_PER_FEED,
                "story_members": FEED_COUNT * STORIES_PER_FEED,
                "feed_id_range": [FEED_ID_BASE + 1, FEED_ID_BASE + FEED_COUNT],
                "cache_state_counts": {
                    "cached": 25,
                    "dirty": 25,
                    "missing": 25,
                    "dirty_missing": 25,
                },
                "key_cleanup": "exact_whitelist",
                "preflight_absent": True,
                "isolated_instance_opt_in": True,
                "fixed_timestamps_utc": {
                    "story_base": STORY_BASE.isoformat(),
                    "cutoff": CUTOFF.isoformat(),
                    "auto_mark_read_cutoff": AUTO_MARK_READ_CUTOFF.isoformat(),
                    "date_filter_start": DATE_FILTER_START.isoformat(),
                    "date_filter_end": DATE_FILTER_END.isoformat(),
                },
            },
            "command_metrics_notes": [
                "call_layer_commands counts client-issued methods and queued pipeline calls, not server-side command execution",
                "server_commandstats is a Redis INFO commandstats delta around one call; includes pipeline MULTI/EXEC, excludes infrastructure PING and the INFO command itself",
                "INFO snapshots are outside latency measurement and are not included in P50/P95 or the server commandstats delta",
            ],
            "environment": {
                "redis_version": self.redis_version,
                "network_guard": os.environ.get("STORY_HASHES_NETGUARD") == "1",
            },
            "scenarios": scenarios,
            "manual_unread_priority": self.capture_manual_unread_priority(),
            "metrics": self.capture_metrics(),
            "commands": commands,
            "latency": latency,
        }

    def test_probe(self):
        result = self.run_probe()
        self._delete_owned_fixture_keys()
        self.fixture_owned = False
        dbsize_after = self.r.dbsize()
        result["key_audit"] = {
            "whitelist_size": len(self.round_keys),
            "dbsize_before": self.dbsize_initial,
            "dbsize_after_cleanup": dbsize_after,
            "no_leftover_owned_keys": dbsize_after == self.dbsize_initial,
            "preflight_absent": True,
            "cleanup": "exact_whitelist",
        }
        if dbsize_after != self.dbsize_initial:
            raise AssertionError(
                "key cleanup leaked or removed keys: before=%s after=%s"
                % (self.dbsize_initial, dbsize_after)
            )
        payload = json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False)
        out_path = os.environ.get("STORY_HASHES_PROBE_OUT")
        if out_path:
            with open(out_path, "w", encoding="utf-8") as handle:
                handle.write(payload + "\n")
            print("STORY_HASHES_PROBE_WROTE %s" % out_path)
        else:
            print("STORY_HASHES_PROBE_JSON_BEGIN")
            print(payload)
            print("STORY_HASHES_PROBE_JSON_END")
