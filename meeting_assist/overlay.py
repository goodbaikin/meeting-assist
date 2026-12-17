"""Always-on-top answer window that screen capture (Zoom share) does not see."""
import ctypes
import ctypes.wintypes as wt
import queue
import threading
import tkinter as tk

WDA_EXCLUDEFROMCAPTURE = 0x11
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
WM_HOTKEY = 0x0312


class Overlay:
    def __init__(self, width=560, height=400, lines=4):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        self.events = queue.Queue()
        self.root = tk.Tk()
        self.root.title("会議補助")
        self.root.attributes("-topmost", True)
        scale = self.root.winfo_fpixels("1i") / 96  # geometry is in physical pixels, fonts in points
        width, height = int(width * scale), int(height * scale)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{width}x{height}+{sw - width - 24}+{sh - height - int(72 * scale)}")
        self.status = tk.Label(self.root, anchor="w", font=("Yu Gothic UI", 10), fg="#555")
        self.status.pack(fill="x", padx=8, pady=(6, 0))
        # pack the bottom rows first so a long answer can never push them out of the window
        self.bar = tk.Frame(self.root)
        self.bar.pack(side="bottom", fill="x", padx=6, pady=(0, 6))
        self.transcript = tk.Label(self.root, anchor="nw", justify="left", wraplength=width - 24,
                                   font=("Yu Gothic UI", 9), fg="#666")
        self.transcript.pack(side="bottom", fill="x", padx=8, pady=(0, 4))
        self.answer = tk.Text(self.root, wrap="char", font=("Yu Gothic UI", 13), height=4,
                              relief="flat", padx=8, pady=6)
        self.answer.pack(fill="both", expand=True, padx=4)
        self.recent = []
        self.max_lines = lines
        self.root.update()
        hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
        self.hidden_from_capture = bool(
            ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))

    def set_status(self, text):
        self.status.config(text=text)

    def clear_answer(self):
        self.answer.delete("1.0", "end")

    def append_answer(self, text):
        self.answer.insert("end", text)
        self.answer.see("end")

    def add_line(self, line):
        self.recent = (self.recent + [line])[-self.max_lines:]
        self.transcript.config(text="\n".join(self.recent))

    def button(self, text, command):
        b = tk.Button(self.bar, text=text, command=command, font=("Yu Gothic UI", 10), relief="groove")
        b.pack(side="left", padx=2)
        return b

    def minimize(self):
        """Minimise to the taskbar; restore by clicking its taskbar button."""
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
