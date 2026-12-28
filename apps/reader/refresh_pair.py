"""Temporary GitHub-hosted measurement. Run explicitly, outside suite discovery."""

import hashlib
import json
import os
import statistics
import subprocess
from pathlib import Path
from time import perf_counter_ns
from types import ModuleType

from django.test import TestCase, override_settings

from apps.reader.tests_refresh_queries import RefreshFixture
from apps.reader.views.feeds import refresh_feeds


BASE = "aaab1601649acf362bb2a1379eaae3912cb45d4d"
VIEW = "apps/reader/views/feeds.py"


def git(*args):
    return subprocess.check_output(["git", *args]).decode().strip()


def digest(data):
    return hashlib.sha256(data).hexdigest()


@override_settings(RATE_LIMITING_ENABLED=False)
class RefreshPair(RefreshFixture, TestCase):
    def test_pair(self):
        self.assertEqual(os.environ["PAIR_RUNNER_ENVIRONMENT"], "github-hosted")
        self.assertEqual(git("rev-parse", BASE + "^{tree}"), "4d3131f44a4409630e231a98a96d322a0c5ddf83")
        self.assertEqual(git("rev-parse", "HEAD"), os.environ["GITHUB_SHA"])
        self.assertEqual(git("diff", "--name-only", BASE, "HEAD").splitlines(), [
            ".github/workflows/ci.yml", "apps/reader/refresh_pair.py",
            "apps/reader/tests_refresh_queries.py", VIEW,
        ])
        source = subprocess.check_output(["git", "show", BASE + ":" + VIEW])
        self.assertEqual(digest(source), "4cf4f049158389e97e22f2e8d37a0cb50910df64ee509e65b004898dc31d4c0c")
        self.assertEqual(digest(Path(VIEW).read_bytes()), "660b8815115cf4d3e3421233e4973e60cf1a0186b21e85607c686687a27edbd9")
        reference = ModuleType("apps.reader.views._refresh_reference")
        reference.__package__ = "apps.reader.views"
        exec(compile(source, BASE + ":" + VIEW, "exec"), reference.__dict__)
        views = {"A": reference.refresh_feeds, "B": refresh_feeds}
        results = []
        for n in (1, 100, 500):
            self.seed(n)
            for name, (data, special, primary) in self.cases().items():
                with self.subTest(n=n, case=name):
                    body, a = self.probe(views["A"], data, scan=True, primary=primary)
                    candidate, b = self.probe(views["B"], data, scan=special, primary=primary)
                    self.assertEqual(body, candidate)
                    delta = tuple(x - y for x, y in zip(a, b))
                    self.assertEqual(delta, (0, 0, 0) if special else (1, 1, n))
                    row = dict(n=n, case=name, A=a, B=b, body_sha256=digest(json.dumps(body, sort_keys=True).encode()))
                    print("refresh_pair", row, flush=True)
                    if name in ("all", "one", "icons", "status", "both"):
                        before = list(self.rows.values())
                        row["rounds"] = [self.measure(views, data, body, r) for r in range(3)]
                        self.assertEqual(list(self.rows.values()), before)
                    results.append(row)
        self.assertEqual(len(results), 24)
        report = dict(
            baseline=BASE, head=git("rev-parse", "HEAD"), tree=git("rev-parse", "HEAD^{tree}"),
            run=os.environ["GITHUB_RUN_ID"], attempt=os.environ["GITHUB_RUN_ATTEMPT"],
            counts=["sql", "all_active_sql", "subscription_from_db"], results=results,
        )
        Path("refresh-pair.json").write_text(json.dumps(report, indent=2) + "\n")

    def measure(self, views, data, expected, r):
        # No query or model instrumentation in the timed region.
        samples = {"A": [], "B": []}
        for i in range(-4, 40):
            for key in ("AB" if (i + r) % 2 == 0 else "BA"):
                request = self.request(data)
                start = perf_counter_ns()
                response = views[key](request)
                elapsed = perf_counter_ns() - start
                self.assertEqual(self.payload(response), expected)
                if i >= 0:
                    samples[key].append(elapsed)
        summary = {key: {"p50_ns": statistics.median(ns), "p95_ns": sorted(ns)[37]} for key, ns in samples.items()}
        summary["median_paired_B_minus_A_ns"] = statistics.median(b - a for a, b in zip(samples["A"], samples["B"]))
        print("refresh_latency", r, summary, flush=True)
        return dict(first="BA" if r % 2 else "AB", summary=summary, samples_ns=samples)
