"""Main window: an always-on-top answer tab plus a settings tab, hidden from screen capture."""
import ctypes
import ctypes.wintypes as wt
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

import sv_ttk
from PIL import ImageTk

from .tray import make_icon

WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0x0, 0x11
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
WM_HOTKEY = 0x0312
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
SWP_REFRESH_FRAME = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020  # NOSIZE|NOMOVE|NOZORDER|NOACTIVATE|FRAMECHANGED
FONT = "Yu Gothic UI"

PALETTES = {
    "dark": {"window": "#1c1c1c", "panel": "#2b2b2b", "text": "#f3f3f3", "sub": "#a0a0a0", "相手": "#60cdff", "自分": "#c8c8c8", "入力": "#f7b500"},
    "light": {"window": "#fafafa", "panel": "#ffffff", "text": "#1b1b1b", "sub": "#5f5f5f", "相手": "#005fb8", "自分": "#5d5d5d", "入力": "#9d5d00"},
}
STATE_COLORS = {"loading": "#a0a0a0", "listening": "#6ccb5f", "paused": "#a0a0a0",
                "busy": "#f7b500", "error": "#ff6b6b"}


class Window:
    def __init__(self, width=560, height=460, lines=4):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        self.events = queue.Queue()
        self.root = tk.Tk()
        self.root.title("会議補助")
        self._icon = ImageTk.PhotoImage(make_icon(64))
        self.root.iconphoto(True, self._icon)
        scale = self.root.winfo_fpixels("1i") / 96  # geometry is in physical pixels, fonts in points
        width, height = int(width * scale), int(height * scale)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{width}x{height}+{sw - width - 24}+{sh - height - int(72 * scale)}")
        self.root.minsize(int(420 * scale), int(320 * scale))
        sv_ttk.set_theme("dark")
        self.max_lines = lines
        self.hidden_from_capture = False

        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=6, pady=6)
        self.answer_tab = ttk.Frame(self.tabs, padding=(10, 8))
        self.settings_tab = ttk.Frame(self.tabs)
        self.tabs.add(self.answer_tab, text="回答")
        self.tabs.add(self.settings_tab, text="設定")
        self._build_answer_tab()

    def _build_answer_tab(self):
        tab = self.answer_tab
        head = ttk.Frame(tab)
        head.pack(fill="x")
        self.head = head
        self.dot = ttk.Label(head, text="●", font=(FONT, 11))
        self.dot.pack(side="left")
        self.status = ttk.Label(head, font=(FONT, 10), anchor="w")
        self.status.pack(side="left", fill="x", expand=True, padx=(6, 0))
        # bottom rows first, so a long answer can never push them out of the window
        self.bar = ttk.Frame(tab)
        self.bar.pack(side="bottom", fill="x", pady=(8, 0))
        self.input = ttk.Entry(tab, font=(FONT, 10))
        self.input.pack(side="bottom", fill="x", pady=(8, 0))
        self.transcript = tk.Text(tab, height=self.max_lines, wrap="char", font=(FONT, 9),
                                  relief="flat", borderwidth=0, highlightthickness=0, padx=8, pady=4,
                                  state="disabled", cursor="arrow")
        self.transcript.pack(side="bottom", fill="x", pady=(8, 0))
        self.answer = tk.Text(tab, wrap="char", font=(FONT, 13), height=4, relief="flat", borderwidth=0,
                              highlightthickness=0, padx=12, pady=10, spacing2=2, state="disabled")
        self.answer.pack(fill="both", expand=True, pady=(8, 0))
        self.answer.tag_config("lead", font=(FONT, 17, "bold"), spacing3=6)  # the line to say out loud
        # read-only, but keep it focusable so the answer can still be selected and copied
        self.answer.bind("<1>", lambda e: self.answer.focus_set())

    def add_controls(self, on_answer, listening, auto, on_text, on_new_meeting):
        """listening / auto: (BooleanVar, callback) pairs; on_text(str) gets typed input."""
        self.placeholder_on = False

        def clear_placeholder(_=None):
            if self.placeholder_on:
                self.input.delete(0, "end")
                self.input.config(foreground=self.palette["text"])
                self.placeholder_on = False

        def send(_=None):
            text = self.input.get().strip()
            if text and not self.placeholder_on:
                self.input.delete(0, "end")
                on_text(text)

        self.input.bind("<FocusIn>", clear_placeholder)
        self.input.bind("<FocusOut>", lambda _: self._show_placeholder())
        self.input.bind("<Return>", send)
        ttk.Button(self.head, text="新しい会議", command=on_new_meeting).pack(
            side="right", padx=(6, 0), before=self.status)  # so a long status cannot push it out
        ttk.Button(self.bar, text="回答する  Ctrl+Alt+Q", style="Accent.TButton",
                   command=on_answer).pack(side="left")
        for text, (var, command) in (("自動回答", auto), ("聞き取り", listening)):
            ttk.Checkbutton(self.bar, text=text, style="Switch.TCheckbutton", variable=var,
                            command=command).pack(side="right", padx=(12, 0))

    def apply(self, window_cfg):
        """Theme, always-on-top and capture exclusion; all take effect immediately."""
        sv_ttk.set_theme(window_cfg["theme"])
        # Sun Valley uses Segoe UI, whose Japanese fallback is widely spaced
        for name in tkfont.names(self.root):
            if name.startswith("SunValley") or name == "TkDefaultFont":
                tkfont.nametofont(name, self.root).configure(family=FONT)
        p = PALETTES[window_cfg["theme"]]
        for w in (self.answer, self.transcript):
            w.config(bg=p["panel"], fg=p["text"], insertbackground=p["text"])
        self.transcript.config(fg=p["sub"])
        for label in ("相手", "自分", "入力"):
            self.transcript.tag_config(label, foreground=p[label], font=(FONT, 9, "bold"))
        self.status.config(foreground=p["sub"])
        self.palette = p
        if self.placeholder_on:
            self.input.config(foreground=p["sub"])
        elif self.focus_get_safe() is not self.input:
            self._show_placeholder()
        self.root.attributes("-topmost", window_cfg["topmost"])
        self.root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
        dark = ctypes.c_int(window_cfg["theme"] == "dark")
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE,
                                                   ctypes.byref(dark), ctypes.sizeof(dark))
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_REFRESH_FRAME)
        affinity = WDA_EXCLUDEFROMCAPTURE if window_cfg["hide_from_capture"] else WDA_NONE
        ok = bool(ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, affinity))
        self.hidden_from_capture = ok and window_cfg["hide_from_capture"]

    def set_status(self, text, state=None):
        self.status.config(text=text)
        if state:
            self.dot.config(foreground=STATE_COLORS[state])

    def _show_placeholder(self):
        if not self.input.get():
            self.input.insert(0, "文字で質問・メモ（Enter で送信）")
            self.input.config(foreground=self.palette["sub"])
            self.placeholder_on = True

    def focus_get_safe(self):
        try:
            return self.root.focus_get()
        except KeyError:  # focus is in a dialog Tk does not know
            return None

    def clear_answer(self):
        self.answer.config(state="normal")
        self.answer.delete("1.0", "end")
        self.answer.config(state="disabled")

    def append_answer(self, text):
        if self.answer.index("end-1c") == "1.0":  # text after a tool call starts with blank lines
            text = text.lstrip()
        self.answer.config(state="normal")
        self.answer.insert("end", text)
        self.answer.tag_add("lead", "1.0", "1.end")
        self.answer.config(state="disabled")
        self.answer.see("1.0")  # the line to say must never scroll away

    def add_line(self, label, text):
        t = self.transcript
        t.config(state="normal")
        if t.index("end-1c") != "1.0":
            t.insert("end", "\n")
        t.insert("end", label, label)
        t.insert("end", "  " + text)
        excess = int(t.index("end-1c").split(".")[0]) - self.max_lines
        if excess > 0:
            t.delete("1.0", f"{excess + 1}.0")
        t.config(state="disabled")
        t.see("end")

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide(self, to_tray):
        """To the tray (no taskbar button) or minimised to the taskbar."""
        if to_tray:
            self.root.withdraw()
        else:
            self.root.iconify()

    def register_hotkeys(self, bindings):
        """bindings: {virtual-key char: callback}, all with Ctrl+Alt. Callbacks run on the UI thread."""
        callbacks = list(bindings.values())

        def loop():
            user32 = ctypes.windll.user32
            for i, key in enumerate(bindings):
                if not user32.RegisterHotKey(None, i + 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord(key)):
                    self.post(lambda k=key: self.set_status(f"Ctrl+Alt+{k} は他のアプリが使用中です"))
            msg = wt.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    self.post(callbacks[msg.wParam - 1])

        threading.Thread(target=loop, daemon=True).start()

    def post(self, fn):
        """Run `fn` on the UI thread (tkinter is not thread-safe)."""
        self.events.put(fn)

    def run(self):
        def pump():
            while True:
                try:
                    self.events.get_nowait()()
                except queue.Empty:
                    break
            self.root.after(50, pump)

        pump()
        self.root.mainloop()
