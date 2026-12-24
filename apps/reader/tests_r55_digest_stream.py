"""R55: a live digest stream must carry the run ledger it was just written.

The worker flips the digest status to terminal inside finish_digest before it
writes options["ledger"] and publishes its own completed event. The stream
generator used to see that status flip and synthesise a receipt-less
completion from the database row. These tests pin the grace path and the
fallback path.
"""

import json
import threading
import time

from django.test import override_settings

from apps.reader import digest_stream
from apps.reader.models import AIDigest
from apps.reader.tests_ai_digest import DigestBase, LOCO_MEM


def _sse_events(chunks):
    events = []
    for chunk in chunks:
        for line in chunk.split("\n"):
            if line.startswith("data: "):
                events.append(json.loads(line[len("data: "):]))
    return events


@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    CACHES=LOCO_MEM,
)
class R55TerminalLedgerTests(DigestBase):
    def _digest(self):
        digest = AIDigest.objects.create(
            user=self.user, window_hours=24, feed_ids=[self.feed_a.pk],
            status="running", options={"stream": True},
        )
        digest_stream.clear(digest.pk)
        digest_stream.publish(digest.pk, {"type": "content_delta", "text": "A"})
        return digest

    def _drain(self, generator, chunks, limit=60):
        for _ in range(limit):
            try:
                chunks.append(next(generator))
            except StopIteration:
                return chunks
        self.fail("stream did not finish: %r" % (chunks,))

    def test_completed_event_published_with_the_ledger_wins_the_race(self):
        from apps.reader.views.ai_digest import _digest_event_generator

        digest = self._digest()
        ledger = {"run_id": "run-55", "actual": {"requests": 1, "tokens": 7}}
        terminal = digest.summary_dict()
        terminal["options"] = dict(terminal.get("options") or {}, ledger=ledger)

        def publish_later():
            time.sleep(0.4)
            digest_stream.publish(digest.pk, {
                "type": "completed", "digest": terminal, "partial": False,
            })

        worker = threading.Thread(target=publish_later, daemon=True)
        worker.start()
        generator = _digest_event_generator(digest.pk, self.user.pk, 0)
        chunks = [next(generator)]
        # The status flips first; the ledger and the worker's own event land later.
        AIDigest.objects.filter(pk=digest.pk).update(status="done")
        self._drain(generator, chunks)
        worker.join(5)
        completed = [e for e in _sse_events(chunks) if e.get("type") == "completed"]
        self.assertEqual(len(completed), 1, _sse_events(chunks))
        self.assertEqual(
            (completed[0]["digest"].get("options") or {}).get("ledger"), ledger
        )
        self.assertTrue(completed[0].get("seq"), completed[0])
        digest_stream.clear(digest.pk)

    def test_without_a_published_terminal_event_the_stream_falls_back_to_the_row(self):
        from apps.reader.views.ai_digest import _digest_event_generator

        digest = self._digest()
        ledger = {"run_id": "run-56", "actual": {"requests": 2, "tokens": 11}}
        options = dict(digest.options or {}, ledger=ledger)
        AIDigest.objects.filter(pk=digest.pk).update(status="done", options=options)
        generator = _digest_event_generator(digest.pk, self.user.pk, 0)
        chunks = []
        self._drain(generator, chunks)
        completed = [e for e in _sse_events(chunks) if e.get("type") == "completed"]
        self.assertEqual(len(completed), 1, _sse_events(chunks))
        self.assertEqual(
            (completed[0]["digest"].get("options") or {}).get("ledger"), ledger
        )
        digest_stream.clear(digest.pk)
