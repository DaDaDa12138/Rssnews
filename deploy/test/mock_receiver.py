"""Receiver for outbound side effects in the integration environment.

Web Push, webhooks and translation are the three paths where a restored queue or
a retried task can produce a real external effect. In the integration
environment they all point here, so "did the restore re-send a notification?"
becomes a file lookup instead of a guess.

GET  /stats          -> counts per path
POST /reset          -> clear counters and log
ANY  /push, /webhook, /translate  -> append the request to MOCK_RECEIVER_LOG
"""

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE = {"requests": 0, "paths": {}}
LOCK = threading.Lock()
LOG_PATH = os.environ.get("MOCK_RECEIVER_LOG", "/tmp/mock-receiver.jsonl")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, status, payload):
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path.rstrip("/") == "/stats":
            with LOCK:
                snapshot = {"requests": STATE["requests"], "paths": dict(STATE["paths"])}
            self._send(200, snapshot)
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        path = self.path.split("?")[0].rstrip("/") or "/"
        if path == "/reset":
            with LOCK:
                STATE["requests"] = 0
                STATE["paths"] = {}
            try:
                os.remove(LOG_PATH)
            except FileNotFoundError:
                pass
            self._send(200, {"ok": True})
            return

        with LOCK:
            STATE["requests"] += 1
            STATE["paths"][path] = STATE["paths"].get(path, 0) + 1
        entry = {
            "at": time.time(),
            "path": path,
            "content_type": self.headers.get("Content-Type", ""),
            "body": raw.decode("utf-8", "replace")[:2000],
        }
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
        if path == "/translate":
            self._send(200, {"translations": [{"detected_source_language": "EN", "text": "mock translation"}]})
        else:
            self._send(200, {"ok": True})


def main():
    port = int(os.environ.get("MOCK_RECEIVER_PORT", "8898"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
