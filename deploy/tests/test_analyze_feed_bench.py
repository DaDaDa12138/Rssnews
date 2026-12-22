import json
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ANALYZER = REPO_ROOT / "deploy" / "ops" / "analyze-feed-bench.py"


def row(corpus, mode, p50, p95, cpu, used, size=3000):
    return {
        "corpus": corpus, "mode": mode, "actual_used": [used],
        "errors": [], "error": None, "fallback_count": 0, "cold_error": None,
        "input_bytes": size, "iterations": 10,
        "wall_samples_ms": [p50] * 10,
        "p50_ms": p50, "p95_ms": p95, "total_cpu_ms_per_parse": cpu,
        "peak_rss_upper_bound_kb": 1000,
    }


class AnalyzerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.corpus = self.root / "corpus"
        self.corpus.mkdir()
        (self.corpus / "a.xml").write_bytes(b"<rss>" + b"a" * 3000 + b"</rss>")
        (self.corpus / "b.xml").write_bytes(b"<rss>" + b"b" * 4000 + b"</rss>")
        self.profile = self.root / "profile.json"
        self.profile.write_text(json.dumps({"active_refresh_sources": 10, "buckets": {"2-16KiB": 10}}))
        rows = []
        for corpus in ("a.xml", "b.xml"):
            rows += [
                row(corpus, "python", 100, 100, 50, "python", size=(3011 if corpus == "a.xml" else 4011)),
                row(corpus, "shadow", 120, 120, 60, "python", size=(3011 if corpus == "a.xml" else 4011)),
                row(corpus, "rust_canary", 120, 120, 60, "rust_canary", size=(3011 if corpus == "a.xml" else 4011)),
                row(corpus, "rust_only", 50, 100, 30, "rust_candidate", size=(3011 if corpus == "a.xml" else 4011)),
                row(corpus, "raw", 30, 30, 10, "rust_raw", size=(3011 if corpus == "a.xml" else 4011)),
            ]
        self.bench = self.root / "bench.json"
        self.bench.write_text(json.dumps({"rows": rows}))

    def run_analyzer(self, *extra):
        out = self.root / "out.json"
        subprocess.run(
            ["python3", str(ANALYZER), "--bench", str(self.bench), "--profile", str(self.profile),
             "--corpus-dir", str(self.corpus), "--out", str(out), "--min-samples", "10", *extra],
            check=True, capture_output=True, text=True,
        )
        return json.loads(out.read_text())

    def test_default_is_shadow_only_and_gate_passes(self):
        data = self.run_analyzer()
        self.assertEqual(data["decision"], "SHADOW_ONLY")
        self.assertFalse(data["adoption_allowed"])
        self.assertFalse(data["production_promotion_allowed"])
        self.assertEqual(data["profile_coverage"], 1.0)
        self.assertEqual(data["benchmark_coverage"], 1.0)
        self.assertTrue(data["cohorts"]["2-16KiB"]["modes"]["rust_only"]["eligible"])

    def test_allow_adoption_is_review_only(self):
        data = self.run_analyzer("--allow-adoption")
        self.assertEqual(data["decision"], "ELIGIBLE_FOR_REVIEW")
        self.assertTrue(data["review_eligible"])
        self.assertFalse(data["adoption_allowed"])
        self.assertFalse(data["production_promotion_allowed"])

    def test_negative_gate_blocks_regression(self):
        rows = json.loads(self.bench.read_text())["rows"]
        for row in rows:
            if row["corpus"] == "a.xml" and row["mode"] == "rust_only":
                row["wall_samples_ms"] = [200] * 10
        self.bench.write_text(json.dumps({"rows": rows}))
        data = self.run_analyzer("--allow-adoption")
        self.assertFalse(data["review_eligible"])
        self.assertEqual(data["decision"], "SHADOW_ONLY")
        reasons = data["cohorts"]["2-16KiB"]["modes"]["rust_only"]["gate_reasons"]
        self.assertTrue(reasons)
        self.assertTrue(any("regression" in r or "reduction" in r for r in reasons))

    def test_missing_mode_row_is_rejected(self):
        rows = json.loads(self.bench.read_text())["rows"]
        rows = [row for row in rows if not (row["corpus"] == "a.xml" and row["mode"] == "raw")]
        self.bench.write_text(json.dumps({"rows": rows}))
        proc = subprocess.run(
            ["python3", str(ANALYZER), "--bench", str(self.bench), "--profile", str(self.profile),
             "--corpus-dir", str(self.corpus), "--out", str(self.root / "out.json")],
            capture_output=True, text=True,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("missing raw rows", proc.stderr)

    def test_mixed_actual_used_is_rejected(self):
        rows = json.loads(self.bench.read_text())["rows"]
        for row in rows:
            if row["corpus"] == "a.xml" and row["mode"] == "rust_only":
                row["actual_used"] = ["rust_candidate", "python"]
        self.bench.write_text(json.dumps({"rows": rows}))
        proc = subprocess.run(
            ["python3", str(ANALYZER), "--bench", str(self.bench), "--profile", str(self.profile),
             "--corpus-dir", str(self.corpus), "--out", str(self.root / "out.json")],
            capture_output=True, text=True,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("actual_used mixed", proc.stderr)

    def test_duplicate_corpus_is_rejected(self):
        (self.corpus / "copy.xml").write_bytes((self.corpus / "a.xml").read_bytes())
        proc = subprocess.run(
            ["python3", str(ANALYZER), "--bench", str(self.bench), "--profile", str(self.profile),
             "--corpus-dir", str(self.corpus), "--out", str(self.root / "out.json")],
            capture_output=True, text=True,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("duplicate corpus payloads", proc.stderr)


if __name__ == "__main__":
    unittest.main()
