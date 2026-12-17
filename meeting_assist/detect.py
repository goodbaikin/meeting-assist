"""Decide whether a transcribed remote utterance is a question worth answering."""
import re

_BACKCHANNEL = re.compile(r"^(そう(です|なん(です)?)?か|なるほど|本当(です)?か|ほんと(う)?(です)?か|ですよね|いいですか)[。？?!！、\s]*$")
_QUESTION_END = re.compile(
    r"(\?|？|ですか|ますか|でしょうか|ませんか|ましたか|でしたか|んですか|のですか|かね|かな|"
    r"って(何|なに)|ってこと|どう(です|でしょう)?|どうして|なぜ|なんで|"
    r"教えて(ください|もらえ(ます|ません)か)?|いかが(です|でしょう)か?|ありますか)[。？?!！\s]*$"
)
MIN_CHARS = 8


def is_question(text):
    text = text.strip()
    if len(text) < MIN_CHARS or _BACKCHANNEL.match(text):
        return False
    return bool(_QUESTION_END.search(text))
