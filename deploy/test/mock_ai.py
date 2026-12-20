"""Deterministic OpenAI-compatible mock used by the R02.1 integration environment.

No real provider is contacted. Behaviour is selected per request with
``X-Mock-Mode`` or the ``MOCK_AI_MODE`` environment variable:

  ok        normal completion, usage returned
  slow:N    sleep N seconds before answering
  fail429   HTTP 429 with an OpenAI-style error body
  fail500   HTTP 500
  no_usage  200 with usage omitted (exercises estimated settlement)
  bad_json  200 with a body that is not valid JSON
  stream    SSE chunks; a `stream: true` request always streams

Counters are exposed at GET /stats; POST /reset clears them and the log.
"""

import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE = {"requests": 0, "streams": 0, "modes": {}, "bytes": 0}
LOCK = threading.Lock()
LOG_PATH = os.environ.get("MOCK_AI_LOG", "/tmp/mock-ai.jsonl")


def _log(entry):
    with open(LOG_PATH, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")


def _completion(model, content, usage=True):
    body = {
        "id": "chatcmpl-mock",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model or "mock-model",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
    }
    if usage:
        body["usage"] = {"prompt_tokens": 120, "completion_tokens": 80, "total_tokens": 200}
    return body


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, status, payload, content_type="application/json"):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path.rstrip("/") == "/stats":
            with LOCK:
                snapshot = dict(STATE)
                snapshot["modes"] = dict(STATE["modes"])
            self._send(200, snapshot)
        elif self.path.rstrip("/") in ("/health", "/v1/health"):
            self._send(200, {"status": "ok"})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        if self.path.rstrip("/") == "/reset":
            with LOCK:
                STATE.update({"requests": 0, "streams": 0, "modes": {}, "bytes": 0})
            try:
                os.remove(LOG_PATH)
            except FileNotFoundError:
                pass
            self._send(200, {"ok": True})
            return

        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            self._send(400, {"error": {"message": "invalid json"}})
            return

        mode = self.headers.get("X-Mock-Mode") or os.environ.get("MOCK_AI_MODE", "ok")
        if payload.get("stream"):
            if mode != "slow_stream":
                mode = "stream"
        if mode.startswith("slow:"):
            delay = float(mode.split(":", 1)[1] or 0)
            time.sleep(min(delay, 600))
            mode = "ok"

        with LOCK:
            STATE["requests"] += 1
            STATE["bytes"] += len(raw)
            STATE["modes"][mode] = STATE["modes"].get(mode, 0) + 1
            if mode in ("stream", "slow_stream"):
                STATE["streams"] += 1

        _log({"mode": mode, "model": payload.get("model"), "bytes": len(raw)})

        if mode == "fail429":
            self._send(429, {"error": {"message": "mock rate limit", "type": "rate_limit_error"}})
            return
        if mode == "fail500":
            self._send(500, {"error": {"message": "mock upstream failure", "type": "server_error"}})
            return
        if mode == "bad_json":
            self._send(200, b"not-json-at-all", content_type="application/json")
            return

        model = payload.get("model") or "mock-model"
        messages = payload.get("messages") or []
        prompt_text = "\n".join(
            str(m.get("content") or "") for m in messages if isinstance(m, dict)
        ) or json.dumps(payload, ensure_ascii=False)
        ids = list(dict.fromkeys(re.findall(r"\[\[#(\d+:[^\],]+)\]\]", prompt_text)))
        if not ids:
            ids = list(dict.fromkeys(re.findall(r"\[\[#([^\],]+)\]\]", prompt_text)))
        citation = " [[#%s]]" % ids[0] if ids else ""
        is_digest = ('"themes"' in prompt_text and '"overview"' in prompt_text) or (
            '"items"' in prompt_text and '"notes"' in prompt_text) or (
            '"items"' in prompt_text and 'one batch' in prompt_text)
        if is_digest:
            items = [{"id": story_id, "summary": "Mock summary for %s." % story_id} for story_id in ids]
            themes = []
            if ids:
                themes.append({"label": "Mock theme", "text": "Mock theme detail.",
                               "sources": ids[:2]})
            content = json.dumps({
                "overview": "Mock digest overview.",
                "notes": "Mock batch notes for " + " ".join(ids[:3]),
                "themes": themes,
                "items": items,
            }, ensure_ascii=False)
            if payload.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("Connection", "close")
                self.end_headers()

                def write_digest_chunk(raw):
                    self.wfile.write(("%x\r\n" % len(raw)).encode() + raw + b"\r\n")
                    self.wfile.flush()

                step = max(1, len(content) // 3)
                for start in range(0, len(content), step):
                    chunk = {
                        "id": "chatcmpl-mock",
                        "object": "chat.completion.chunk",
                        "choices": [{"index": 0, "delta": {"content": content[start:start + step]}}],
                    }
                    write_digest_chunk(("data: " + json.dumps(chunk) + "\n\n").encode())
                    time.sleep(1.5 if mode == "slow_stream" else 0.05)
                write_digest_chunk(b"data: [DONE]\n\n")
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
                self.close_connection = True
                return
            self._send(200, _completion(model, content, usage=(mode != "no_usage")))
            return
        if payload.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()

            def write_chunk(raw):
                self.wfile.write(("%x\r\n" % len(raw)).encode() + raw + b"\r\n")
                self.wfile.flush()

            pieces = ["Mock ", "digest ", "line."]
            if citation:
                pieces.append(citation)
            for piece in pieces:
                chunk = {
                    "id": "chatcmpl-mock",
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {"content": piece}}],
                }
                write_chunk(("data: " + json.dumps(chunk) + "\n\n").encode())
                time.sleep(1.5 if mode == "slow_stream" else 0.05)
            write_chunk(b"data: [DONE]\n\n")
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
            self.close_connection = True
            return

        content = "Mock summary of the supplied stories." + citation
        if mode == "long":
            content = "Mock long answer. " + ("This sentence repeats to exercise scrolling. " * 80) + citation
        self._send(200, _completion(model, content, usage=(mode != "no_usage")))


def main():
    port = int(os.environ.get("MOCK_AI_PORT", "8899"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
