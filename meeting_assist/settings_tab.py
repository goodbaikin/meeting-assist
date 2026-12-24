"""Settings tab: edits a copy of the config and hands it to `on_save(cfg, api_key)`."""
import copy
import tkinter as tk
from tkinter import filedialog, ttk

from .settings import server_url

FONT = "Yu Gothic UI"
DEFAULT_DEVICE = "（既定のデバイス）"
MODELS = ["large-v3-turbo", "kotoba-tech/kotoba-whisper-v2.0-faster", "large-v3"]
THEMES = {"ダーク": "dark", "ライト": "light"}


class SettingsTab:
    def __init__(self, parent, cfg, speakers, mics, on_save):
        self.cfg, self.on_save = cfg, on_save
        self.body = self._scrollable(parent)
        self.body.columnconfigure(1, weight=1)
        self.row = 0
        h, a, w = cfg["hermes"], cfg["audio"], cfg["window"]

        self._section("Hermes")
        self.base_url = self._entry("接続先 URL", h["base_url"])
        self.profile = self._entry("プロファイル", h["profile"])
        self.api_key = self._entry("API キー", h["api_key"], show="•")

        self._section("回答")
        self.my_name = self._entry("自分の名前（呼ばれ方）", cfg["my_name"])
        self.auto = self._switch("相手の質問に自動で回答する", cfg["auto_answer"])
        self._label("前提資料")
        files = ttk.Frame(self.body)
        # Segoe UI: Japanese UI fonts draw "\\" as a yen sign, which garbles paths
        self.files = tk.Listbox(files, height=3, font=("Segoe UI", 9), relief="flat", highlightthickness=0,
                                borderwidth=0, activestyle="none")
        for p in cfg["context_files"]:
            self.files.insert("end", p)
        self.files.pack(fill="x")
        buttons = ttk.Frame(files)
        buttons.pack(fill="x", pady=(4, 0))
        ttk.Button(buttons, text="追加…", command=self._add_file).pack(side="left")
        ttk.Button(buttons, text="削除", command=self._remove_file).pack(side="left", padx=(6, 0))
        self._place(files)

        self._section("音声（再起動後に反映）")
        self.speaker = self._combo("相手の音（出力デバイス）", a["speaker"], [DEFAULT_DEVICE] + speakers)
        self.mic = self._combo("自分のマイク", a["mic"], [DEFAULT_DEVICE] + mics)
        self.model = self._combo("認識モデル", a["model"], MODELS, editable=True)
        self.hint = self._entry("用語ヒント", a["hint"])
        self._note("指定すると認識精度が下がることがあります（実測 8.5% → 10.9%）")

        self._section("サーバー（再起動後に反映）")
        self.asr_url = self._entry("音声認識", a["asr_url"])
        self.judge_url = self._entry("質問の判定", cfg["judge"]["url"])
        self._note("127.0.0.1 ならこの PC で起動します。別の PC で動かすときは、その IP アドレスを入れます\n"
                   "空にすると、音声認識は Whisper、質問の判定は文末の決まりを使います")

        self._section("ウィンドウ")
        self.theme = tk.StringVar(value=next(k for k, v in THEMES.items() if v == w["theme"]))
        self._label("テーマ")
        box = ttk.Frame(self.body)
        for name in THEMES:
            ttk.Radiobutton(box, text=name, value=name, variable=self.theme).pack(side="left", padx=(0, 12))
        self._place(box)
        self.topmost = self._switch("常に手前に表示する", w["topmost"])
        self.hide_capture = self._switch("画面共有や録画に映さない", w["hide_from_capture"])
        self.close_to_tray = self._switch("閉じるときはタスクトレイにしまう", w["close_to_tray"])

        foot = ttk.Frame(self.body)
        foot.grid(row=self.row, column=0, columnspan=2, sticky="ew", pady=(16, 8))
        ttk.Button(foot, text="保存", style="Accent.TButton", command=self._save).pack(side="left")
        self.message = ttk.Label(foot, font=(FONT, 9))
        self.message.pack(side="left", padx=(10, 0))

    def _scrollable(self, parent):
        canvas = tk.Canvas(parent, highlightthickness=0, borderwidth=0)
        bar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        body = ttk.Frame(canvas, padding=(14, 6, 14, 6))
        body.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        item = canvas.create_window((0, 0), window=body, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(item, width=e.width))
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        wheel = lambda e: canvas.yview_scroll(int(-e.delta / 120), "units")  # noqa: E731
        canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", wheel))
        canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))
        self.canvas = canvas
        return body

    def recolor(self, panel_bg, window_bg):
        self.canvas.config(bg=window_bg)
        self.files.config(bg=panel_bg)

    def _section(self, title):
        ttk.Label(self.body, text=title, font=(FONT, 11, "bold")).grid(
            row=self.row, column=0, columnspan=2, sticky="w", pady=(14 if self.row else 4, 4))
        self.row += 1

    def _label(self, text):
        ttk.Label(self.body, text=text).grid(row=self.row, column=0, sticky="nw", padx=(0, 12), pady=4)

    def _place(self, widget):
        widget.grid(row=self.row, column=1, sticky="ew", pady=4)
        self.row += 1

    def _note(self, text):
        ttk.Label(self.body, text=text, font=(FONT, 8)).grid(row=self.row, column=1, sticky="w")
        self.row += 1

    def _entry(self, label, value, show=""):
        var = tk.StringVar(value=value)
        self._label(label)
        self._place(ttk.Entry(self.body, textvariable=var, show=show))
        return var

    def _combo(self, label, value, choices, editable=False):
        var = tk.StringVar(value=value or DEFAULT_DEVICE)
        self._label(label)
        self._place(ttk.Combobox(self.body, textvariable=var, values=choices,
                                 state="normal" if editable else "readonly"))
        return var

    def _switch(self, text, value):
        var = tk.BooleanVar(value=value)
        ttk.Checkbutton(self.body, text=text, style="Switch.TCheckbutton", variable=var).grid(
            row=self.row, column=0, columnspan=2, sticky="w", pady=4)
        self.row += 1
        return var

    def _add_file(self):
        for p in filedialog.askopenfilenames(title="前提資料を選ぶ",
                                             filetypes=[("テキスト", "*.md *.txt"), ("すべて", "*.*")]):
            self.files.insert("end", p)

    def _remove_file(self):
        for i in reversed(self.files.curselection()):
            self.files.delete(i)

    def _save(self):
        cfg = copy.deepcopy(self.cfg)
        device = lambda v: "" if v == DEFAULT_DEVICE else v  # noqa: E731
        cfg["my_name"] = self.my_name.get().strip()
        cfg["auto_answer"] = self.auto.get()
        cfg["context_files"] = list(self.files.get(0, "end"))
        cfg["hermes"].update(base_url=self.base_url.get().strip(), profile=self.profile.get().strip())
        cfg["audio"].update(speaker=device(self.speaker.get()), mic=device(self.mic.get()),
                            model=self.model.get().strip(), hint=self.hint.get().strip(),
                            asr_url=server_url(self.asr_url.get(), 8766))
        cfg["judge"]["url"] = server_url(self.judge_url.get(), 8765)
        self.asr_url.set(cfg["audio"]["asr_url"])
        self.judge_url.set(cfg["judge"]["url"])
        cfg["window"].update(theme=THEMES[self.theme.get()], topmost=self.topmost.get(),
                             hide_from_capture=self.hide_capture.get(), close_to_tray=self.close_to_tray.get())
        self.message.config(text=self.on_save(cfg, self.api_key.get().strip()))
        self.cfg = cfg

    def set_auto(self, value):
        self.auto.set(value)
