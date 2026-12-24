"""The speech and judge servers as child processes, and the mode that runs only them for the app on another PC."""
import subprocess
import threading
from pathlib import Path

import pystray

from . import single
from .tray import make_icon


def start(command, app, log=None):
    # cwd: not the app's folder, so a running server never blocks replacing the app
    return subprocess.Popen(command.replace("{app}", str(app)), cwd=Path.home(), stdout=log, stderr=log,
                            creationflags=subprocess.CREATE_NO_WINDOW)


def stop(procs):
    for proc in procs:  # /T: a uv venv python.exe is a launcher with the real interpreter as its child
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                       capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)


def lan_commands(cfg):
    """The configured server commands, made reachable from other PCs."""
    return [c + " --host 0.0.0.0" for c in (cfg["audio"]["asr_command"], cfg["judge"]["command"]) if c]


def serve(cfg, app, instance):
    """`MeetingAssist.exe --server`: no window and no recording, only the servers and a tray icon to quit."""
    done = threading.Event()
    logs = app / "logs"
    logs.mkdir(exist_ok=True)
    with open(logs / "server.log", "a", encoding="utf-8") as log:
        procs = [start(c, app, log) for c in lan_commands(cfg)]
        icon = pystray.Icon("meeting-assist", make_icon(), "会議補助（サーバー）",
                            pystray.Menu(pystray.MenuItem("終了", lambda: icon.stop())))

        def watch_servers():
            while not done.wait(5):
                if any(p.poll() is not None for p in procs):
                    icon.notify("サーバーが止まりました。logs\\server.log を確認してください", "会議補助")
                    return

        threading.Thread(target=watch_servers, daemon=True).start()
        threading.Thread(target=single.watch, daemon=True,
                         args=(instance, done, lambda: icon.notify("サーバーとして動作中です", "会議補助"))).start()
        try:
            icon.run()
        finally:
            done.set()
            stop(procs)
