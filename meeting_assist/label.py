"""Label a finished meeting with Claude (via Hermes) to grow the judge's training data.

python -m meeting_assist.label logs/20261218-2303.txt  ->  logs/20261218-2303.labels.jsonl
Each remote line becomes {"context": [...], "text": ..., "label": 1|0|null}; null = Claude was unsure.
Looking at the whole meeting (including whether I answered) makes this far easier than the live call.
"""
import json
import re
import sys
from pathlib import Path

from . import settings
from .hermes import HermesClient

CHUNK, OVERLAP, CONTEXT = 150, 20, 8
LINE = re.compile(r"^\d\d:\d\d:\d\d \[(.+?)\] (.*)$")
PROMPT = """次は会議の文字起こしの一部です。[相手] は会議の相手、[自分] は私です。音声認識の誤りを多く含みます。
[相手] の各行について、相手が私に向けて質問・確認・依頼・同意を求めていて、私が返事か対応をすべき行の番号を挙げてください。
相手の独り言、作業の実況、自問自答、説明、相槌、同席者への発言は含めません。後ろの流れ（私が答えたか、相手が自分で答えたか）も判断に使ってください。
[相手] には複数の人の声が混ざることがあります。相手側の人どうしの質問や依頼は含めません。
どちらとも取れない行は unsure に入れてください。ツールは使わず、次の形の JSON だけを返してください。
{"to_me": [行番号, ...], "unsure": [行番号, ...]}

"""


def parse(path):
    lines = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        m = LINE.match(raw)
        if m:
            lines.append((m.group(1), m.group(2)))
    return lines


def ask(client, lines, start, me=""):
    body = "\n".join(f"{i + 1}: [{who}] {text}" for i, (who, text) in enumerate(lines[start:start + CHUNK], start))
    out = []
    who_am_i = f"私の名前は「{me}」です。音声認識で似た音の別の名前になっていることもあります。\n" if me else ""
    client.ask(who_am_i + PROMPT + body, out.append)
    m = re.search(r"\{.*\}", "".join(out), re.S)
    return json.loads(m.group(0)) if m else {"to_me": [], "unsure": []}


def main(path, config="config.toml", env=".env"):
    cfg = settings.load(config, env)
    h = cfg["hermes"]
    client = HermesClient(h["base_url"], h["api_key"], h["profile"])
    client.start(f"会議ラベル付け {Path(path).stem}")
    lines = parse(path)
    to_me, unsure = set(), set()
    for start in range(0, len(lines), CHUNK - OVERLAP):
        got = ask(client, lines, start, cfg["my_name"])
        to_me |= set(got.get("to_me", []))
        unsure |= set(got.get("unsure", []))
    out = Path(path).with_suffix(".labels.jsonl")
    with open(out, "w", encoding="utf-8") as f:
        for i, (who, text) in enumerate(lines):
            if who != "相手":
                continue
            n = i + 1
            label = None if n in unsure - to_me else int(n in to_me)
            context = [f"[{w}] {t}" for w, t in lines[max(0, i - CONTEXT):i]]
            f.write(json.dumps({"n": n, "context": context, "text": text, "label": label,
                                "me": cfg["my_name"]}, ensure_ascii=False) + "\n")
    print(f"{out}: {len(to_me)} addressed to me, {len(unsure - to_me)} unsure")


if __name__ == "__main__":
    main(*sys.argv[1:])
