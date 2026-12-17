"""Entry point: python -m meeting_assist [config.toml]"""
import datetime as dt
import os
import queue
import sys
import threading
import tomllib
from pathlib import Path

from . import audio
from .detect import is_question
from .hermes import HermesClient, build_message
from .meeting import Meeting
from .overlay import Overlay

# config.toml, .env and logs/ live next to the exe when frozen, else at the repo root
ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent


def load_config(path):
    cfg = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    key_file = ROOT / ".env"
    if key_file.exists():
        for line in key_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("MEETING_ASSIST_API_KEY="):
                cfg.setdefault("hermes", {})["api_key"] = line.split("=", 1)[1].strip()
    cfg["context"] = "\n\n".join(
        f"## {p}\n" + Path(p).read_text(encoding="utf-8", errors="replace")
        for p in cfg.get("context_files", []))
    return cfg


class App:
    def __init__(self, cfg):
        self.cfg = cfg
        self.ui = Overlay()
        h = cfg["hermes"]
        self.hermes = HermesClient(h["base_url"], h["api_key"], h.get("profile", "default"))
        self.auto = cfg.get("auto_answer", True)
        self.listening = threading.Event()
        self.listening.set()
        self.meeting = Meeting(cfg.get("new_meeting_after_min", 10) * 60)
        self.session_gen = 0
        self.lock = threading.Lock()
        self.busy = False
        self.pending = False
        self.segments = queue.Queue()
        self.stop = threading.Event()
        self.logs = ROOT / "logs"
        self.logs.mkdir(exist_ok=True)
        self.log = self.open_transcript()
        self.app_log = open(self.logs / "app.log", "a", encoding="utf-8")

    def open_transcript(self):
        return open(self.logs / f"{dt.datetime.now():%Y%m%d-%H%M}.txt", "a", encoding="utf-8")

    def status(self, text):
        share = "" if self.ui.hidden_from_capture else " ／ 注意: 画面共有に映ります"
        # the window is invisible to screenshots and the exe has no console, so keep a file trail
        self.app_log.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {text}\n")
        self.app_log.flush()
        self.ui.post(lambda: self.ui.set_status(text + share))

    def start(self):
        self.ui.button("回答 (Ctrl+Alt+Q)", self.trigger)
        self.listen_button = self.ui.button("", self.toggle_listening)
        self.auto_button = self.ui.button("", self.toggle_auto)
        self.refresh_buttons()
        self.ui.register_hotkeys({"Q": self.trigger, "A": self.toggle_auto, "H": self.ui.minimize})
        threading.Thread(target=self.listen_safely, daemon=True).start()
        self.status("音声認識モデルを読み込み中")
        self.ui.run()
        self.stop.set()

    def refresh_buttons(self):
        self.listen_button.config(text=f"聞き取り: {'ON' if self.listening.is_set() else 'OFF'}")
        self.auto_button.config(text=f"自動回答: {'ON' if self.auto else 'OFF'}")

    def listen_safely(self):
        try:
            self.listen()
        except BaseException as e:  # the windowed exe has no console, so surface it in the window
            self.status(f"音声の準備に失敗: {e}")

    def listen(self):
        a = self.cfg.get("audio", {})
        asr = audio.Transcriber(a.get("model", "large-v3-turbo"), a.get("device", "cuda"),
                                a.get("compute_type", "float16"), a.get("hint", ""))
        for label, dev in audio.open_sources(a.get("speaker", ""), a.get("mic", "")).items():
            threading.Thread(target=audio.capture,
                             args=(label, dev, self.segments, self.stop, self.listening),
                             daemon=True).start()
        self.status("聞き取り中")
        while not self.stop.is_set():
            label, utterance = self.segments.get()
            text = asr(utterance)
            if not text or not self.listening.is_set():
                continue
            line = f"[{label}] {text}"
            if self.meeting.add(line):
                self.log.close()
                self.log = self.open_transcript()
                self.status("長い空白のあとなので、新しい会議として扱います")
            self.log.write(f"{dt.datetime.now():%H:%M:%S} {line}\n")
            self.log.flush()
            self.ui.post(lambda ln=line: self.ui.add_line(ln))
            if self.auto and label == "相手" and is_question(text):
                self.trigger()

    def toggle_auto(self):
        self.auto = not self.auto
        self.refresh_buttons()

    def toggle_listening(self):
        if self.listening.is_set():
            self.listening.clear()
            self.status("聞き取りを停止中")
        else:
            self.listening.set()
            self.status("聞き取り中")
        self.refresh_buttons()

    def trigger(self):
        """Coalesces requests that arrive while an answer is streaming into one follow-up."""
        with self.lock:
            if self.busy:
                self.pending = True
                return
            self.busy = True
        threading.Thread(target=self.answer, daemon=True).start()

    def answer(self):
        while True:
            gen, end, new, first = self.meeting.unsent()
            if gen != self.session_gen:
                self.hermes.session_id, self.session_gen = None, gen
            self.ui.post(self.ui.clear_answer)
            self.status("回答案を作成中")
            try:
                if self.hermes.session_id is None:
                    self.hermes.start(f"会議補助 {dt.datetime.now():%Y-%m-%d %H:%M}")
                ttfb, total = self.hermes.ask(build_message(new, self.cfg["context"], first),
                                              lambda d: self.ui.post(lambda: self.ui.append_answer(d)))
                self.meeting.delivered(gen, end)
                self.status(f"回答済み（最初の文字 {ttfb or 0:.1f}秒／完了 {total:.1f}秒）")
            except Exception as e:  # network or API failure must not kill the listener
                self.status(f"回答に失敗: {e}")
            with self.lock:
                if not self.pending:
                    self.busy = False
                    return
                self.pending = False


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else ROOT / "config.toml"
    os.chdir(ROOT)
    App(load_config(path)).start()


if __name__ == "__main__":
    main()
