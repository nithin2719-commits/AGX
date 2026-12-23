"""A stand-in for a model server, for tests: an OpenAI-compatible endpoint on a free local port that
streams a scripted answer word by word, and keeps score of what it was asked and whether the client
hung up before the end. Nothing here talks to a real model or the network."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeModel:
    MODEL = "fake-1"

    def __init__(self, replies=None, delay=0.02):
        self.replies = list(replies or [])      # answers, used in order; then an echo of the question
        self.delay = delay                      # seconds between words
        self.requests = []                      # every chat request body, as received
        self.words_sent = []                    # per request: words written
        self.words_total = []                   # per request: words the whole answer had
        self.dropped = 0                        # requests the client closed before the end
        self.finished = 0
        self.lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = json.dumps({"data": [{"id": fake.MODEL}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                with fake.lock:
                    fake.requests.append(req)
                    n = len(fake.requests) - 1
                    reply = fake.replies.pop(0) if fake.replies else None
                if reply is None:
                    last = [m for m in req.get("messages", []) if m.get("role") == "user"][-1:]
                    said = last[0]["content"] if last else ""         # what was typed, without the note AGX puts in front of it
                    reply = "Echo: " + (said.split("</context>\n\n", 1)[-1] if isinstance(said, str) else "")[:200]
                words = reply.split(" ")
                with fake.lock:
                    fake.words_sent.append(0)
                    fake.words_total.append(len(words))
                if not req.get("stream"):
                    body = json.dumps({"choices": [{"message": {"role": "assistant", "content": reply}}]}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    for i, w in enumerate(words):
                        piece = w + ("" if i == len(words) - 1 else " ")
                        self.wfile.write(("data: " + json.dumps({"choices": [{"delta": {"content": piece}}]}) + "\n\n").encode())
                        self.wfile.flush()
                        with fake.lock:
                            fake.words_sent[n] += 1
                        time.sleep(fake.delay)
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                    with fake.lock:
                        fake.finished += 1
                except (BrokenPipeError, ConnectionResetError, OSError):
                    with fake.lock:
                        fake.dropped += 1

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def register(self, state_dir, pid="fake"):
        """Make AGX see this model as a local OpenAI-compatible provider (in a test's own state)."""
        with open(f"{state_dir}/custom-providers.json", "w") as f:
            json.dump({pid: {"label": "Fake model", "url": self.url, "local": True, "anon": True,
                             "models": [self.MODEL]}}, f)

    def wait_for(self, what, timeout=6.0):
        """Poll until what(self) is true; return whether it became so."""
        end = time.time() + timeout
        while time.time() < end:
            if what(self):
                return True
            time.sleep(0.05)
        return what(self)
