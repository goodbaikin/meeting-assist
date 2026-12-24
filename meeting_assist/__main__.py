"""Entry point: python -m meeting_assist [config.toml]"""
import datetime as dt
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import wave
from pathlib import Path

import numpy as np

from . import audio, judge, settings, single
from .detect import is_question
from .hermes import HermesClient, Reveal, build_message
from .meeting import Meeting
from .overlay import Window
from .settings_tab import SettingsTab
from .tray import Tray

PAUSE_S = 1.0  # quiet time after which the remote side counts as having finished
NEAR = 8  # lines: I am part of the conversation when I spoke within this many

# config.toml, .env and logs/ live next to the exe when frozen, else at the repo root
ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"


class App:
    def __init__(self, config_path):
        self.config_path = config_path
        self.cfg = settings.load(config_path, ENV)
        self.ui = Window()
        self.hermes = self.new_client()
        self.auto = self.cfg["auto_answer"]
        self.auto_var = tk.BooleanVar(value=self.auto)
        self.listen_var = tk.BooleanVar(value=self.cfg["listening"])
        self.listening = threading.Event()
        if self.cfg["listening"]:
            self.listening.set()
        self.meeting = Meeting()
        self.session_gen = 0
        self.lock = threading.Lock()
        self.busy = False
        self.pending = None  # None, "auto" or "ask": what to do once the running answer is done
        self.remote_talking = threading.Event()
        self.remote_count = 0
        self.told_tray = False
        self.segments = queue.Queue()
        self.stop = threading.Event()
        self.logs = ROOT / "logs"
        self.logs.mkdir(exist_ok=True)
        self.log = self.open_transcript()
        self.app_log = open(self.logs / "app.log", "a", encoding="utf-8")
        self.servers = []
        self.judge_ok = False
        try:
            self.context = settings.context_text(self.cfg)
        except OSError as e:
            self.context = ""
            self.status(f"前提資料を読めません: {e}", "error")

    def new_client(self):
        h = self.cfg["hermes"]
        return HermesClient(h["base_url"], h["api_key"], h["profile"])

    def open_transcript(self):
        return open(self.logs / f"{dt.datetime.now():%Y%m%d-%H%M}.txt", "a", encoding="utf-8")

    def status(self, text, state=None):
        # the window is invisible to screenshots and the exe has no console, so keep a file trail
        self.app_log.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {text}\n")
        self.app_log.flush()
        self.ui.post(lambda: self.ui.set_status(
            text + ("" if self.ui.hidden_from_capture else " ／ 画面共有に映ります"), state))

    def idle_state(self):
        return "listening" if self.listening.is_set() else "paused"

    def start(self, instance):
        threading.Thread(target=single.watch, daemon=True,
                         args=(instance, self.stop, lambda: self.ui.post(self.ui.show))).start()
        self.ui.add_controls(self.trigger, (self.listen_var, self.on_listen_switch),
                             (self.auto_var, self.on_auto_switch), self.on_text, self.new_meeting)
        speakers, mics = audio.device_names()
        self.settings_tab = SettingsTab(self.ui.settings_tab, self.cfg, speakers, mics, self.save_settings)
        self.apply_window()
        self.tray = Tray(on_show=lambda: self.ui.post(self.ui.show),
                         on_toggle_listening=lambda: self.ui.post(self.toggle_listening),
                         is_listening=self.listening.is_set,
                         on_quit=lambda: self.ui.post(self.quit))
        self.ui.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.ui.register_hotkeys({"Q": self.trigger, "A": self.toggle_auto, "H": self.hide})
        a, j = self.cfg["audio"], self.cfg["judge"]
        for url, command in ((a["asr_url"], a["asr_command"]), (j["url"], j["command"])):
            if command and settings.on_this_pc(url):
                # cwd: not our folder, so a running server never blocks replacing the app
                self.servers.append(subprocess.Popen(command.replace("{app}", str(ROOT)), cwd=Path.home(),
                                                     creationflags=subprocess.CREATE_NO_WINDOW))
        if j["url"]:
            threading.Thread(target=self.wait_for_judge, daemon=True).start()
        threading.Thread(target=self.listen_safely, daemon=True).start()
        self.status("音声認識モデルを読み込み中", "loading")
        self.ui.run()
        self.stop.set()
        self.tray.stop()
        for proc in self.servers:  # /T: a uv venv python.exe is a launcher with the real interpreter as its child
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                           capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)

    def apply_window(self):
        self.ui.apply(self.cfg["window"])
        self.settings_tab.recolor(self.ui.palette["panel"], self.ui.palette["window"])

    def hide(self):
        to_tray = self.cfg["window"]["close_to_tray"]
        self.ui.hide(to_tray)
        if to_tray and not self.told_tray:
            self.tray.notify("タスクトレイで動作中です。アイコンをダブルクリックすると戻ります")
            self.told_tray = True

    def on_close(self):
        if self.cfg["window"]["close_to_tray"]:
            self.hide()
        else:
            self.quit()

    def quit(self):
        self.stop.set()
        self.ui.root.destroy()

    def save_settings(self, cfg, api_key):
        """Called by the settings tab; returns the message to show next to the save button."""
        old = self.cfg
        try:
            context = settings.context_text(cfg)
        except OSError as e:
            return f"前提資料を読めません: {e}"
        settings.save(self.config_path, cfg)
        if api_key != old["hermes"]["api_key"]:
            settings.save_key(ENV, api_key)
        cfg["hermes"]["api_key"] = api_key
        self.cfg = cfg
        self.auto = cfg["auto_answer"]
        self.auto_var.set(self.auto)
        if cfg["hermes"] != old["hermes"] or context != self.context:
            self.context = context
            self.hermes = self.new_client()
            self.meeting.resend_all()
        self.apply_window()
        restart = cfg["audio"] != old["audio"] or cfg["judge"] != old["judge"]
        return "保存しました" + ("。音声とサーバーの設定は再起動後に反映されます" if restart else "")

    def listen_safely(self):
        try:
            self.listen()
        except BaseException as e:  # the windowed exe has no console, so surface it in the window
            self.status(f"音声の準備に失敗: {e}", "error")

    def listen(self):
        a = self.cfg["audio"]
        asr = self.transcriber(a)
        for label, find in audio.open_sources(a["speaker"], a["mic"]).items():
            threading.Thread(target=audio.capture,
                             args=(label, find, self.segments, self.stop, self.listening,
                                   lambda text: self.status(text, self.idle_state()),
                                   self.remote_talking if label == "相手" else None),
                             daemon=True).start()
        self.status("聞き取り中" if self.listening.is_set() else "聞き取りを停止中", self.idle_state())
        while not self.stop.is_set():
            label, utterance = self.segments.get()
            text = asr(utterance)
            if not self.listening.is_set():
                continue
            if text:
                self.record(label, text)
            if a["save_audio"]:
                self.save_audio(label, utterance, text)
            if label == "相手" and text:
                self.remote_count += 1
                if self.auto and self.addressed_to_me(text):
                    self.trigger(auto=True)
                elif self.auto and any(ln.startswith("[自分]") for ln in self.meeting.recent(NEAR + 1)[:-1]):
                    threading.Thread(target=self.answer_after_pause, args=(self.remote_count,), daemon=True).start()

    def answer_after_pause(self, count):
        """While I am in the conversation most remote lines are for me, whatever their form ("それはどうやってんの",
        "矛盾してくるの"), and the judge sees only one line at a time. So ask Hermes at each pause; it may say WAIT."""
        quiet = 0.0
        while quiet < PAUSE_S:
            if self.stop.wait(0.1) or self.remote_count != count:
                return  # the remote side went on: its next line starts this again
            quiet = 0.0 if self.remote_talking.is_set() else quiet + 0.1
        self.trigger(auto=True)

    def transcriber(self, a):
        def whisper():
            return audio.Transcriber(a["model"], a["device"], a["compute_type"], a["hint"])

        if not a["asr_url"]:
            return whisper()

        def on_fallback(e):
            self.status(f"音声認識サーバーに接続できないため、Whisper に切り替えます: {e}", "error")

        asr = audio.RemoteTranscriber(a["asr_url"], a["words"], whisper, on_fallback)
        # our own server loads in a few seconds; do not load Whisper for nothing meanwhile. One on another PC
        # is either up already or off, so do not hold up a meeting for it.
        for _ in range(45 if settings.on_this_pc(a["asr_url"]) else 3):
            if ready := asr.ready() or self.stop.wait(2):
                break
        self.status("音声認識サーバーで文字起こしします" if ready else
                    f"音声認識サーバー（{a['asr_url']}）に接続できません。Whisper で文字起こしします")
        if not ready:
            asr.wait_for_server()
        return asr

    def record(self, label, text):
        """Add a transcript line from any thread: meeting state, log file and window."""
        line = f"[{label}] {text}"
        with self.lock:
            self.meeting.add(line)
            self.log.write(f"{dt.datetime.now():%H:%M:%S} {line}\n")
            self.log.flush()
        self.ui.post(lambda: self.ui.add_line(label, text))

    def new_meeting(self):
        """The next line goes to a new Hermes session and transcript file."""
        with self.lock:
            self.meeting.new()
            self.log.close()
            self.log = self.open_transcript()
        self.ui.clear_answer()
        self.status("新しい会議を始めました", self.idle_state())

    def wait_for_judge(self):
        """The server loads alongside Whisper (~20 s); report when it answers, even if no question came yet."""
        while not self.stop.is_set() and not self.judge_ok:
            try:
                judge.probability(self.cfg["judge"]["url"], [], "準備確認")
            except OSError:
                self.stop.wait(2)
                continue
            self.judge_ok = True
            self.status("判定サーバーの準備ができました", self.idle_state())

    def addressed_to_me(self, text):
        j = self.cfg["judge"]
        if not j["url"] or not self.judge_ok:  # wait_for_judge reports when it is up
            return is_question(text)
        context = self.meeting.recent(9)[:-1]  # the utterance itself was just recorded
        try:
            p = judge.probability(j["url"], context, text, self.cfg["my_name"])
        except OSError as e:  # down: answer with the old rules and poll, as a PC that is off costs 3 s per request
            self.status(f"判定サーバーに接続できないため、文末で判定します: {e}", "error")
            self.judge_ok = False
            threading.Thread(target=self.wait_for_judge, daemon=True).start()
            return is_question(text)
        self.app_log.write(f"{dt.datetime.now():%H:%M:%S} judge {p:.3f} {text}\n")
        self.app_log.flush()
        return p >= j["threshold"]

    def save_audio(self, label, samples, text):
        """Keep each utterance with its transcript so other ASR models can be compared later."""
        with self.lock:
            folder = self.logs / Path(self.log.name).stem
        folder.mkdir(exist_ok=True)
        name = f"{dt.datetime.now():%H%M%S-%f}"[:10] + ("_remote" if label == "相手" else "_me") + ".wav"
        with wave.open(str(folder / name), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(audio.RATE)
            w.writeframes((np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes())
        with open(folder / "manifest.tsv", "a", encoding="utf-8") as f:
            f.write(f"{name}\t{label}\t{text}\n")

    def on_text(self, text):
        """Typed question or note: always answered, even while listening is paused."""
        self.record("入力", text)
        self.trigger()

    def on_auto_switch(self):
        self.auto = self.auto_var.get()
        self.settings_tab.set_auto(self.auto)

    def toggle_auto(self):
        self.auto_var.set(not self.auto_var.get())
        self.on_auto_switch()

    def on_listen_switch(self):
        if self.listen_var.get():
            self.listening.set()
            self.status("聞き取り中", "listening")
        else:
            self.listening.clear()
            self.status("聞き取りを停止中", "paused")
        # a restart must not start listening to whatever is playing after the meeting
        self.cfg["listening"] = self.listen_var.get()
        settings.save(self.config_path, self.cfg)

    def toggle_listening(self):
        self.listen_var.set(not self.listen_var.get())
        self.on_listen_switch()

    def trigger(self, auto=False):
        """Coalesces requests that arrive while an answer is streaming into one follow-up."""
        with self.lock:
            if self.busy:
                self.pending = "auto" if auto and self.pending != "ask" else "ask"
                return
            self.busy = True
        threading.Thread(target=self.answer, args=(auto,), daemon=True).start()

    def answer(self, auto):
        while True:
            gen, end, new, first = self.meeting.unsent()
            hermes = self.hermes
            if gen != self.session_gen:
                hermes.session_id, self.session_gen = None, gen
            if not auto:
                self.ui.post(self.ui.clear_answer)
            reveal = Reveal(lambda: self.ui.post(self.ui.clear_answer),
                            lambda text: self.ui.post(lambda: self.ui.append_answer(text)))

            def on_tool(name, reveal=reveal):
                reveal.restart()
                self.status(f"調べています（{name}）", "busy")

            self.status("回答案を作成中", "busy")
            try:
                if hermes.session_id is None:
                    hermes.start(f"会議補助 {dt.datetime.now():%Y-%m-%d %H:%M}")
                ttfb, total = hermes.ask(build_message(new, self.context, first, self.cfg["my_name"], auto),
                                         reveal.delta, on_tool)
                self.meeting.delivered(gen, end)
                self.status(f"回答済み（最初の文字 {ttfb or 0:.1f}秒／完了 {total:.1f}秒）" if reveal.shown
                            else f"返事は不要と判断（{total:.1f}秒）", self.idle_state())
            except Exception as e:  # network or API failure must not kill the listener
                self.status(f"回答に失敗: {e}", "error")
            with self.lock:
                if not self.pending:
                    self.busy = False
                    return
                auto, self.pending = self.pending == "auto", None


def main():
    instance = single.claim()
    if instance is None:
        return
    path = sys.argv[1] if len(sys.argv) > 1 else ROOT / "config.toml"
    os.chdir(ROOT)
    # every model (Whisper, and the servers', which inherit this) lives next to the app
    os.environ["HF_HOME"] = str(ROOT / "models")
    App(path).start(instance)


if __name__ == "__main__":
    main()
