import numpy as np

from meeting_assist.detect import is_question
from meeting_assist.hermes import build_message
from meeting_assist.segmenter import Segmenter


def frames(seconds, amp):
    n = int(seconds * 10)
    rng = np.random.default_rng(0)
    return [(rng.standard_normal(1600) * amp).astype(np.float32) for _ in range(n)]


def feed(seg, chunks):
    return [u for f in chunks if (u := seg.push(f)) is not None]


def test_speech_between_silences_is_one_utterance_with_preroll():
    seg = Segmenter()
    out = feed(seg, frames(1, 0.001) + frames(1.5, 0.1) + frames(1, 0.001))
    assert len(out) == 1
    # 0.3 s preroll + 1.5 s speech + 0.7 s trailing silence
    assert len(out[0]) == 16000 * 25 // 10


def test_short_noise_burst_is_dropped():
    seg = Segmenter()
    assert feed(seg, frames(1, 0.001) + frames(0.2, 0.1) + frames(1, 0.001)) == []


def test_long_speech_is_cut_at_max_length():
    seg = Segmenter(max_ms=5000)
    assert len(feed(seg, frames(12, 0.1))) == 2


def test_question_detection():
    assert is_question("この API の入力値はどこで検証していますか")
    assert is_question("スリープ復帰のときは問題ないんでしょうか？")
    assert not is_question("そうですか")
    assert not is_question("次の議題に移ります。")


def test_first_message_carries_instructions_and_context_only_once():
    first = build_message(["[相手] 質問ですか"], "資料本文", first=True)
    later = build_message(["[相手] 次ですか"], "資料本文", first=False)
    assert "資料本文" in first and "[相手] 質問ですか" in first
    assert "資料本文" not in later and "[相手] 次ですか" in later
