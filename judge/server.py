"""Local judge server for meeting-assist.

python judge/server.py --adapter <dir> [--host 0.0.0.0] [--port 8765] [--bf16] [--hf-home D:\\hf]
POST /judge {"context": ["[相手] ...", "[自分] ..."], "text": "...", "me": "my name"} -> {"p": 0.93}
"""
import argparse
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ap = argparse.ArgumentParser()
ap.add_argument("--adapter")
ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 serves other PCs; there is no login, so limit the port in the firewall")
ap.add_argument("--port", type=int, default=8765)
ap.add_argument("--bf16", action="store_true")
ap.add_argument("--hf-home", help="Hugging Face cache, for when the app starts us without HF_HOME set")
args = ap.parse_args()
if args.hf_home:
    os.environ["HF_HOME"] = args.hf_home
from model import load, probability  # noqa: E402  (after HF_HOME is set)

model, enc = load(q4=not args.bf16, adapter=args.adapter)
model.eval()
lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with lock:
            p = probability(model, enc, body.get("context", []), body["text"], body.get("me", ""))
        data = json.dumps({"p": p}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()
