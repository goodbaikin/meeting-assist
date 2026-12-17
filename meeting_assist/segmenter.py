"""Split a continuous mono stream into utterances by short-term energy."""
from collections import deque

import numpy as np


class Segmenter:
    """Feed fixed-size frames; returns a finished utterance or None.

    The noise floor adapts to the quietest recent frames so a fan or line hum
    does not count as speech.
    """

    def __init__(self, rate=16000, frame_ms=100, preroll_ms=300, end_silence_ms=700,
                 max_ms=20000, min_speech_ms=400, min_rms=0.004):
        self.frame = rate * frame_ms // 1000
        self.preroll = deque(maxlen=preroll_ms // frame_ms)
        self.end_frames = end_silence_ms // frame_ms
        self.max_frames = max_ms // frame_ms
        self.min_speech_frames = min_speech_ms // frame_ms
        self.min_rms = min_rms
        self.floor = min_rms
        self.buf = []
        self.speech = 0
        self.silence = 0

    def push(self, frame):
        rms = float(np.sqrt(np.mean(np.square(frame)))) if len(frame) else 0.0
        voiced = rms > max(self.min_rms, self.floor * 3)
        if not voiced:
            self.floor = 0.95 * self.floor + 0.05 * max(rms, self.min_rms / 4)
        if not self.buf:
            if voiced:
                self.buf = list(self.preroll) + [frame]
                self.speech, self.silence = 1, 0
            else:
                self.preroll.append(frame)
            return None
        self.buf.append(frame)
        if voiced:
            self.speech += 1
            self.silence = 0
        else:
            self.silence += 1
        if self.silence >= self.end_frames or len(self.buf) >= self.max_frames:
            return self._finish()
        return None

    def _finish(self):
        buf, speech = self.buf, self.speech
        self.buf, self.speech, self.silence = [], 0, 0
        self.preroll.clear()
        if speech < self.min_speech_frames:
            return None
        return np.concatenate(buf).astype(np.float32)
