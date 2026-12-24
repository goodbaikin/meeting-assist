"""Local speech server for meeting-assist: Haas-ja-v1.5 (ONNX Runtime, CPU) or Cohere Transcribe 2 (GPU).

python asr/server.py haas --haas-repo <Haas-ASR checkout> --model <Haas-ja-v1.5-int8 dir> [--port 8766]
python asr/server.py cohere [--model CohereLabs/cohere-transcribe-2.0] [--host 0.0.0.0] [--port 8766] [--hf-home D:\\hf]
POST /transcribe {"audio": base64 float32 16 kHz mono, "words": ["Gerrit=ゲリット", ...]} -> {"text": "..."}

Haas: the model directory comes from third-intelligence/Haas-ja-v1.5-ONNX and the runner (ondevice.onnx)
from https://github.com/third-intelligence/Haas-ASR; needs onnxruntime, numpy, soundfile, tokenizers.
`words` is its custom vocabulary. Cohere: needs torch with CUDA and transformers>=5.27; it has no
custom vocabulary, so `words` is ignored.
"""
import argparse
import base64
import json
import os
import sys
import threading
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("engine", choices=["haas", "cohere"])
ap.add_argument("--model")
ap.add_argument("--haas-repo")
ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 serves other PCs; there is no login, so limit the port in the firewall")
ap.add_argument("--port", type=int, default=8766)
ap.add_argument("--mode", default="verbatim", help="Haas: verbatim keeps fillers, as the judge's training data does")
ap.add_argument("--hf-home", help="Hugging Face cache, for when the app starts us without HF_HOME set")
args = ap.parse_args()
if args.hf_home:
    os.environ["HF_HOME"] = args.hf_home


def haas_engine():
    sys.path.insert(0, args.haas_repo)
    from ondevice.onnx.boosting import Vocabulary
    from ondevice.onnx.run import OnnxTranscriber

    asr = OnnxTranscriber(Path(args.model), provider="cpu")
    vocabulary = lru_cache(maxsize=8)(lambda words: Vocabulary.parse(list(words)) if words else None)
    return lambda audio, words: asr.transcribe(audio, mode=args.mode, vocabulary=vocabulary(words))


def cohere_engine():
    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

    name = args.model or "CohereLabs/cohere-transcribe-2.0"
    processor = AutoProcessor.from_pretrained(name)
    # use_kernels=False: transformers would otherwise fetch hub kernels that need triton, absent on Windows
    model = AutoModelForSpeechSeq2Seq.from_pretrained(name, dtype=torch.bfloat16, device_map="cuda",
                                                      use_kernels=False).eval()

    @torch.inference_mode()
    def transcribe(audio, _words):
        inputs = processor.apply_transcription_request(audio, language="ja").to(model.device, dtype=model.dtype)
        ids = model.generate(**inputs)
        return processor.decode(ids, skip_special_tokens=True, audio_chunk_index=inputs["audio_chunk_index"])[0]

    return transcribe


transcribe = {"haas": haas_engine, "cohere": cohere_engine}[args.engine]()
lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        audio = np.frombuffer(base64.b64decode(body["audio"]), dtype=np.float32)
        with lock:
            text = transcribe(audio, tuple(body.get("words", [])))
        data = json.dumps({"text": text}, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()
