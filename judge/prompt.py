"""The judge prompt, shared by train.py and server.py so both encode utterances identically."""
NOUL_Q = ("「判定する発言」は、相手が私に向けて質問・確認・依頼をしていて、私が返事や対応をすべきものですか。"
          "相手の独り言、作業の実況、自問自答、相槌は「いいえ」とします。")
INSTR = "次の文章を読んで、質問に「はい」か「いいえ」だけで答えてください。"
CONTEXT_LINES = 8


def state(context, text, me=""):
    ctx = "\n".join(context[-CONTEXT_LINES:]) or "（なし）"
    who = f"私（{me}）" if me else "私"
    return (f"会議の文字起こしです。[相手]は会議の相手、[自分]は{who}です。音声認識の誤りを含みます。\n"
            f"直前の発言:\n{ctx}\n判定する発言:\n[相手] {text}")


class Encoder:
    """Token ids for one utterance, plus the ids of the はい / いいえ answers."""

    def __init__(self, tok):
        self.tok = tok
        self.head, self.tail = tok.apply_chat_template(
            [{"role": "user", "content": "@@Q@@"}], tokenize=False, add_generation_prompt=True).split("@@Q@@")
        self.yes, self.no = self.ids("はい")[0], self.ids("いいえ")[0]

    def ids(self, s):
        return self.tok(s, add_special_tokens=False)["input_ids"]

    def __call__(self, context, text, me=""):
        # the passage and the question are tokenised separately, as the base judge was trained
        return self.ids(f"{self.head}文章: {state(context, text, me)}\n\n") + self.ids(f"{INSTR}\n質問: {NOUL_Q}{self.tail}")
