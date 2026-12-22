"""Ask a Hermes profile through the API server and stream the answer."""
import json
import time
import urllib.request

TYPED = "[入力]"
FIRST_TURN = """これから会議の文字起こしを少しずつ送ります。[相手] は会議の相手、[自分] は私の発言です。
[入力] は私が会議中に文字で打った質問かメモで、相手には聞こえていません。
あなたの役目は、相手の質問に私がその場で口に出せる回答案を出すことです。
- 1行目に結論を一文で。続けて根拠や補足を最大3行。
- 根拠のない推測はしない。分からなければ「確認して後で回答します」とし、確認すべき点を1行で示す。
- 会議の流れと前提資料で答えられるなら、ツールを使わずすぐ答える。
- それで足りないときや、[入力] で資料や過去のセッションを指定されたときは、ツールで確かめてから答える。
- ツールは調べるためだけに使い、ファイルの変更や外部への送信はしない。
"""

ASK = """
直近の相手の質問への回答案を出してください。"""
ASK_TYPED = """
最後の [入力] に答えてください。質問なら会議の流れを踏まえて簡潔に答え、メモなら「記録しました」とだけ返してください。
読んでおく資料やセッションの指定なら、読んでから、把握した要点を3行以内で返してください。"""


def build_message(new_lines, context, first):
    parts = []
    if first:
        parts.append(FIRST_TURN)
        if context:
            parts.append("前提資料:\n" + context)
    parts.append("文字起こし（前回からの追加分）:\n" + ("\n".join(new_lines) or "（追加なし）"))
    parts.append(ASK_TYPED if any(ln.startswith(TYPED) for ln in new_lines) else ASK)
    return "\n".join(parts)


class HermesClient:
    def __init__(self, base, key, profile, timeout=120):
        self.base = base.rstrip("/")
        self.headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        self.profile = profile
        self.timeout = timeout
        self.session_id = None

    def _post(self, path, body):
        req = urllib.request.Request(self.base + path, json.dumps(body).encode(), self.headers)
        return urllib.request.urlopen(req, timeout=self.timeout)

    def start(self, title):
        with self._post("/api/sessions", {"profile": self.profile, "title": title,
                                          "source": "meeting-assist"}) as r:
            self.session_id = json.load(r)["session"]["id"]
        return self.session_id

    def ask(self, message, on_delta, on_tool=lambda name: None):
        """Stream one turn; returns (seconds to first delta, total seconds)."""
        t0 = time.monotonic()
        first = None
        event = None
        with self._post(f"/api/sessions/{self.session_id}/chat/stream", {"message": message}) as r:
            for raw in r:
                line = raw.decode("utf-8").rstrip("\n")
                if line.startswith("event: "):
                    event = line[7:]
                elif line.startswith("data: ") and event == "assistant.delta":
                    if first is None:
                        first = time.monotonic() - t0
                    on_delta(json.loads(line[6:]).get("delta", ""))
                elif line.startswith("data: ") and event == "tool.started":
                    on_tool(json.loads(line[6:]).get("tool_name") or "")
                elif line.startswith("data: ") and event in ("error", "run.failed"):
                    raise RuntimeError(line[6:][:300])
        return first, time.monotonic() - t0
