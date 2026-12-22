"""Ask a Hermes profile through the API server and stream the answer."""
import json
import time
import urllib.request

TYPED = "[入力]"
WAIT = "（待ち）"
FIRST_TURN = """これから会議の文字起こしを少しずつ送ります。[相手] は会議の相手、[自分] は私の発言です。
[相手] には複数の人の声が混ざることがあります。
[入力] は私が会議中に文字で打った質問かメモで、相手には聞こえていません。
あなたの役目は、相手の質問に私がその場で口に出せる回答案を出すことです。私は話しながら横目で読むので、短さが最優先です。
- 1行目は、そのまま読み上げれば答えになる話し言葉の一文（40字まで）。聞かれたことにだけ答える。
- 続きは、突っ込まれたときの補足を「・」で最大2つ（各40字まで）。要らなければ書かない。
- 相手が別々の話を混同しているときは、1行目でどの話かを分ける（例:「それはAの話で、Bは別の試験です」）。
- 必ず私の立場で答える。相手やほかの人が言うことは書かない。
- 根拠のない推測はしない。確かめていないことは「未確認です」とし、分からなければ「確認して後で回答します」とする。
- 会議の流れと前提資料で答えられるなら、ツールを使わずすぐ答える。
- それで足りないときや、[入力] で資料や過去のセッションを指定されたときは、ツールで確かめてから答える。
- ツールは調べるためだけに使い、ファイルの変更や外部への送信はしない。
"""

ASK = """
直近の相手の質問への回答案を出してください。"""
ASK_AUTO = f"""
私が今返す言葉が要るときだけ、回答案を出してください（質問、確認、依頼、誤解や矛盾の指摘など）。
相手が話の途中、相槌だけ、私がもう答え終えた、ほかの人どうしの会話、のどれかなら「{WAIT}」とだけ返してください。"""
ASK_TYPED = """
最後の [入力] に答えてください。質問なら会議の流れを踏まえて簡潔に答え、メモなら「記録しました」とだけ返してください。
読んでおく資料やセッションの指定なら、読んでから、把握した要点を3行以内で返してください。"""


def build_message(new_lines, context, first, me="", auto=False):
    """auto: nobody pressed the button, so the model may answer WAIT when no reply is needed."""
    parts = []
    if first:
        parts.append(FIRST_TURN)
        if me:
            parts.append(f"私の呼ばれ方（音声認識の聞き間違いを含む）: {me}\n")
        if context:
            parts.append("前提資料:\n" + context)
    parts.append("文字起こし（前回からの追加分）:\n" + ("\n".join(new_lines) or "（追加なし）"))
    parts.append(ASK_TYPED if any(ln.startswith(TYPED) for ln in new_lines) else ASK_AUTO if auto else ASK)
    return "\n".join(parts)


class Reveal:
    """Keep the previous answer on screen until the new one turns out to be more than WAIT."""

    def __init__(self, clear, show):
        self.clear, self.show = clear, show
        self.buf, self.shown = "", False

    def delta(self, text):
        if self.shown:
            self.show(text)
            return
        self.buf = (self.buf + text).lstrip()
        if self.buf and not WAIT.startswith(self.buf[:len(WAIT)]):
            self.clear()
            self.show(self.buf)
            self.shown = True

    def restart(self):
        """Text before a tool call is only a preamble; the answer starts over after it."""
        if self.shown:
            self.clear()
        self.buf, self.shown = "", False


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
