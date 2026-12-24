"""Load and save config.toml and the API key in .env (no Windows imports, so it is testable)."""
import copy
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

KEY_NAME = "MEETING_ASSIST_API_KEY"

DEFAULTS = {
    "my_name": "",  # how others address me; tells the judge and the labeller who "me" is
    "auto_answer": True,
    "listening": True,  # the last on/off of 聞き取り, restored at start
    "context_files": [],
    "hermes": {"base_url": "http://127.0.0.1:8642", "profile": "default"},
    "audio": {"model": "large-v3-turbo", "device": "cuda", "compute_type": "float16",
              "speaker": "", "mic": "", "hint": "", "save_audio": False,
              # asr_url: asr/server.py (Cohere or Haas) instead of Whisper; words: "written=reading" terms (Haas only)
              "asr_url": "", "asr_command": "", "words": []},
    # url empty: fall back to the sentence-ending rules in detect.py
    "judge": {"url": "", "threshold": 0.5, "command": ""},
    "window": {"theme": "dark", "close_to_tray": True, "topmost": True, "hide_from_capture": True},
}


def _merge(base, override):
    out = copy.deepcopy(base)
    for k, v in override.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load(config_path, env_path):
    """Config with defaults filled in, plus hermes.api_key from .env."""
    path = Path(config_path)
    cfg = _merge(DEFAULTS, tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {})
    cfg["hermes"]["api_key"] = read_key(env_path)
    return cfg


def server_url(text, port):
    """A server address as typed: "192.168.1.30" or "host:8766" is enough; empty stays empty."""
    text = text.strip().rstrip("/")
    if not text:
        return ""
    if "://" not in text:
        text = "http://" + text
    return text if urlsplit(text).port else f"{text}:{port}"


def on_this_pc(url):
    """Whether the app has to start the server itself."""
    return urlsplit(url).hostname in (None, "localhost", "127.0.0.1", "::1")


def context_text(cfg):
    return "\n\n".join(f"## {p}\n" + Path(p).read_text(encoding="utf-8", errors="replace")
                       for p in cfg["context_files"])


def _value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, list):
        return "[" + ", ".join(_value(x) for x in v) + "]"
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def save(config_path, cfg):
    """Write cfg as TOML; the API key never goes here (see save_key)."""
    lines = [f"{k} = {_value(v)}" for k, v in cfg.items() if not isinstance(v, dict)]
    for table, values in cfg.items():
        if isinstance(values, dict):
            lines += ["", f"[{table}]"]
            lines += [f"{k} = {_value(v)}" for k, v in values.items() if k != "api_key"]
    Path(config_path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def read_key(env_path):
    path = Path(env_path)
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith(KEY_NAME + "="):
                return line.split("=", 1)[1].strip()
    return ""


def save_key(env_path, key):
    """Replace only our line so other entries in .env survive."""
    path = Path(env_path)
    lines = [ln for ln in (path.read_text(encoding="utf-8").splitlines() if path.exists() else [])
             if not ln.startswith(KEY_NAME + "=")]
    path.write_text("\n".join(lines + [f"{KEY_NAME}={key}"]) + "\n", encoding="utf-8")
