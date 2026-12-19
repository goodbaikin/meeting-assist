"""Local Haas-ja-v1.5 speech server for meeting-assist (ONNX Runtime on the CPU, so no GPU memory).

python asr/server.py --haas-repo <Haas-ASR checkout> --model <Haas-ja-v1.5-int8 dir> [--port 8766]
POST /transcribe {"audio": base64 float32 16 kHz mono, "words": ["Gerrit=ゲリット", ...]} -> {"text": "..."}

The model directory comes from third-intelligence/Haas-ja-v1.5-ONNX; the runner (ondevice.onnx) from
https://github.com/third-intelligence/Haas-ASR. Needs onnxruntime, numpy, soundfile and tokenizers.
"""
import argparse
import base64
import json
import sys
import threading
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("--haas-repo", required=True)
ap.add_argument("--model", required=True)
ap.add_argument("--port", type=int, default=8766)
ap.add_argument("--mode", default="verbatim", help="verbatim keeps fillers, as Whisper and the judge's training data do")
args = ap.parse_args()
sys.path.insert(0, args.haas_repo)
from ondevice.onnx.boosting import Vocabulary  # noqa: E402  (after the checkout is on sys.path)
from ondevice.onnx.run import OnnxTranscriber  # noqa: E402

asr = OnnxTranscriber(Path(args.model), provider="cpu")
lock = threading.Lock()


@lru_cache(maxsize=8)
def vocabulary(words):
    return Vocabulary.parse(list(words)) if words else None


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        audio = np.frombuffer(base64.b64decode(body["audio"]), dtype=np.float32)
        with lock:
            text = asr.transcribe(audio, mode=args.mode, vocabulary=vocabulary(tuple(body.get("words", []))))
        data = json.dumps({"text": text}, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
