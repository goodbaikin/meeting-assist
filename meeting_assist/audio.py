"""Capture the remote side (speaker loopback) and my mic, then transcribe utterances."""
import base64
import ctypes
import json
import os
import sys
import threading
import time
import urllib.request

import numpy as np
import soundcard as sc  # must initialise COM before anything else does on this thread

from .segmenter import Segmenter

RATE = 16000
FRAME = RATE // 10
CHECK_EVERY = 20  # frames (2 s) between checks whether the device to record has changed
HALLUCINATIONS = ("ご視聴ありがとうございました", "チャンネル登録よろしくお願いします")


def _add_cuda_dll_dirs():
    """ctranslate2 loads cuBLAS/cuDNN by name; the pip wheels (or the exe bundle) keep them under nvidia/."""
    root = os.path.join(getattr(sys, "_MEIPASS", os.path.join(sys.prefix, "Lib", "site-packages")), "nvidia")
    for pkg in ("cublas", "cudnn"):
        path = os.path.join(root, pkg, "bin")
        if os.path.isdir(path):
            os.add_dll_directory(path)
            os.environ["PATH"] = path + os.pathsep + os.environ["PATH"]


def _pick(devices, name):
    if not name:
        return None
    for d in devices:
        if name.lower() in d.name.lower():
            return d
    raise LookupError(f"audio device not found: {name!r}; available: {[d.name for d in devices]}")


def device_names():
    """(output device names, microphone names) for the settings tab."""
    return [d.name for d in sc.all_speakers()], [d.name for d in sc.all_microphones()]


def open_sources(speaker_name="", mic_name=""):
    """{label: function returning the device to record now}. An empty name follows the Windows default,
    so switching between speakers and headphones moves the recording too. Raises if a name matches nothing."""
    def remote():
        speaker = _pick(sc.all_speakers(), speaker_name) or sc.default_speaker()
        return sc.get_microphone(speaker.id, include_loopback=True)

    def mine():
        return _pick(sc.all_microphones(), mic_name) or sc.default_microphone()

    sources = {"相手": remote, "自分": mine}
    for find in sources.values():
        find()
    return sources


def capture(label, find, out, stop, active, report, talking=None):
    """Record `find()` and put (label, utterance) on `out` until `stop` is set.

    Every CHECK_EVERY frames `find()` is asked again; when it names another device (the default output
    was switched) or the device fails (unplugged), recording reopens on the current one. `report(text)`
    is told about each switch and failure. While `active` is clear the device keeps being drained so
    no stale audio is replayed on resume, but nothing is segmented. `talking` (an Event) is set while
    an utterance is in progress.
    """
    ctypes.windll.ole32.CoInitializeEx(None, 0)
    current = problem = None
    while not stop.is_set():
        try:
            device = find()
            if device.id != current:
                if current is not None or problem:
                    report(f"{label}の音声を「{device.name}」から取り込みます")
                current, problem = device.id, None
            seg = Segmenter(rate=RATE)
            with device.recorder(samplerate=RATE, channels=1, blocksize=FRAME) as rec:
                n = 0
                while not stop.is_set():
                    frame = rec.record(numframes=FRAME)[:, 0]
                    n += 1
                    if n % CHECK_EVERY == 0 and find().id != current:
                        break
                    if not active.is_set():
                        seg = Segmenter(rate=RATE)
                        if talking:
                            talking.clear()
                        continue
                    utterance = seg.push(frame)
                    if talking:
                        (talking.set if seg.buf else talking.clear)()
                    if utterance is not None:
                        out.put((label, utterance))
        except Exception as e:  # device unplugged or busy: keep trying, so it resumes when it is back
            if str(e) != problem:
                report(f"{label}の音声を取り込めません: {e}")
            problem, current = str(e), None
            if talking:
                talking.clear()
            stop.wait(1)


def voice_gate():
    """Silero VAD (CPU): skip utterances with no voice, which ASR models turn into stock phrases."""
    _add_cuda_dll_dirs()
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    return lambda audio: bool(get_speech_timestamps(audio, VadOptions()))


def _clean(text):
    # Whisper's well-known sign-offs on silence or noise; they never occur in a work meeting
    for phrase in HALLUCINATIONS:
        text = text.replace(phrase, "")
    return text.strip() if text.strip(" 。、!?！？") else ""


class Transcriber:
    def __init__(self, model="large-v3-turbo", device="cuda", compute_type="float16", hint=""):
        _add_cuda_dll_dirs()
        from faster_whisper import WhisperModel

        self.has_voice = voice_gate()
        self.model = WhisperModel(model, device=device, compute_type=compute_type)
        self.hint = hint or None
        self.lock = threading.Lock()
        # the first CUDA run is ~60x slower; pay it at startup (self() would skip silence)
        list(self.model.transcribe(np.zeros(RATE, dtype=np.float32), language="ja")[0])

    def __call__(self, audio):
        # Whisper invents "ありがとうございました" from noise, so skip segments Silero VAD
        # finds no voice in. Gate only: trimming with vad_filter cost 0.4 points of CER.
        if not self.has_voice(audio):
            return ""
        with self.lock:
            segments, _ = self.model.transcribe(
                np.asarray(audio, dtype=np.float32), language="ja", beam_size=5,
                condition_on_previous_text=False, initial_prompt=self.hint,
            )
            text = "".join(s.text for s in segments).strip()
        return _clean(text)


class RemoteTranscriber:
    """asr/server.py (Cohere Transcribe 2 or Haas-ja-v1.5). While it does not answer, utterances go to a local Whisper,
    loaded on first use so it costs no GPU memory while the server works. The server is polled in the background
    meanwhile: a PC that is off makes every request run into its timeout, too slow for a meeting."""

    def __init__(self, url, words, fallback, on_fallback):
        self.url = url.rstrip("/") + "/transcribe"
        self.words = list(words)
        self.fallback, self.on_fallback = fallback, on_fallback
        self.local = None
        self.down = False
        self.has_voice = voice_gate()

    def _post(self, audio, timeout=10):
        body = json.dumps({"audio": base64.b64encode(np.asarray(audio, dtype=np.float32).tobytes()).decode(),
                           "words": self.words}).encode()
        req = urllib.request.Request(self.url, body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)["text"]

    def ready(self):
        try:
            self._post(np.zeros(RATE // 2, dtype=np.float32), timeout=3)
            return True
        except OSError:
            return False

    def __call__(self, audio):
        if not self.has_voice(audio):
            return ""
        if not self.down:
            try:
                return _clean(self._post(audio))
            except OSError as e:
                self.on_fallback(e)
                self.wait_for_server()
        if self.local is None:
            self.local = self.fallback()
        return self.local(audio)

    def wait_for_server(self):
        """Use Whisper until the server answers again."""
        def poll():
            while not self.ready():
                time.sleep(5)
            self.down = False

        self.down = True
        threading.Thread(target=poll, daemon=True).start()
