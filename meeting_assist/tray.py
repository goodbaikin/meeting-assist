"""Notification-area icon. pystray runs its own message loop on a worker thread."""
import threading

import pystray
from PIL import Image, ImageDraw


def make_icon(size=64):
    """A speech bubble on a blue tile; also used for the window and the exe icon."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 64
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=14 * s, fill="#0067c0")
    d.rounded_rectangle([12 * s, 14 * s, 52 * s, 42 * s], radius=10 * s, fill="white")
    d.polygon([(20 * s, 40 * s), (20 * s, 52 * s), (32 * s, 41 * s)], fill="white")
    for x in (22, 32, 42):
        d.ellipse([(x - 3) * s, 25 * s, (x + 3) * s, 31 * s], fill="#0067c0")
    return img


class Tray:
    def __init__(self, on_show, on_toggle_listening, is_listening, on_quit):
        menu = pystray.Menu(
            pystray.MenuItem("表示", lambda: on_show(), default=True),
            pystray.MenuItem("聞き取り", lambda: on_toggle_listening(), checked=lambda _: is_listening()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("終了", lambda: on_quit()),
        )
        self.icon = pystray.Icon("meeting-assist", make_icon(), "会議補助", menu)
        threading.Thread(target=self.icon.run, daemon=True).start()

    def notify(self, message):
        self.icon.notify(message, "会議補助")

    def stop(self):
        self.icon.stop()
