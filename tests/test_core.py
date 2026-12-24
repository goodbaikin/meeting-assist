import io
import json

import numpy as np

from meeting_assist.detect import is_question
from meeting_assist.hermes import WAIT, HermesClient, Reveal, build_message
from meeting_assist.meeting import Meeting
from meeting_assist import settings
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


def test_typed_input_asks_for_an_answer_to_it_instead_of_the_remote_question():
    spoken = build_message(["[相手] 次ですか"], "", first=False)
    typed = build_message(["[相手] 次ですか", "[入力] IRQL って何？"], "", first=False)
    assert "最後の [入力] に答えて" in typed and "最後の [入力] に答えて" not in spoken


def test_only_an_automatic_request_may_be_declined():
    lines = ["[相手] そうですね"]
    assert WAIT in build_message(lines, "", first=False, auto=True)
    assert WAIT not in build_message(lines, "", first=False)
    assert WAIT not in build_message(lines + ["[入力] メモ"], "", first=False, auto=True)


def test_previous_answer_stays_until_a_real_one_arrives():
    screen = ["前の回答"]
    reveal = Reveal(screen.clear, screen.append)
    for d in ("\n（", "待ち", "）", "\n"):
        reveal.delta(d)
    assert screen == ["前の回答"] and not reveal.shown
    reveal = Reveal(screen.clear, screen.append)
    for d in ("調べ", "ます"):
        reveal.delta(d)
    reveal.restart()  # a tool call follows, so that was a preamble
    for d in ("（", "MANA）の話です", "。"):
        reveal.delta(d)
    assert "".join(screen) == "（MANA）の話です。"


def test_failed_delivery_resends_lines_and_first_turn_instructions():
    m = Meeting()
    m.add("[相手] a")
    gen, end, new, first = m.unsent()
    assert (new, first) == (["[相手] a"], True)
    # request failed: nothing is marked delivered
    m.add("[相手] b")
    assert m.unsent()[2:] == (["[相手] a", "[相手] b"], True)
    gen, end, _, _ = m.unsent()
    m.delivered(gen, end)
    m.add("[相手] c")
    assert m.unsent()[2:] == (["[相手] c"], False)


def test_stream_reports_tool_calls_and_answer_text(monkeypatch):
    events = [("assistant.delta", {"delta": "確認します"}), ("tool.started", {"tool_name": "read_file"}),
              ("assistant.delta", {"delta": "結論"})]
    body = "".join(f"event: {e}\ndata: {json.dumps(d)}\n\n" for e, d in events).encode()
    client, seen = HermesClient("http://x", "k", "p"), []
    monkeypatch.setattr(client, "_post", lambda path, msg: io.BytesIO(body))
    client.ask("q", seen.append, lambda name: seen.append(("tool", name)))
    assert seen == ["確認します", ("tool", "read_file"), "結論"]


def test_new_meeting_drops_old_lines_and_ignores_stale_delivery():
    m = Meeting()
    m.add("[相手] old")
    stale_gen, stale_end, _, _ = m.unsent()
    m.new()
    m.add("[相手] next meeting")
    m.delivered(stale_gen, stale_end)  # an answer from the old meeting finishing late
    assert m.unsent()[2:] == (["[相手] next meeting"], True)


def test_resend_all_reprimes_a_new_session_with_the_whole_meeting():
    m = Meeting()
    m.add("[相手] a")
    gen, end, _, _ = m.unsent()
    m.delivered(gen, end)
    m.add("[相手] b")
    m.resend_all()
    m.delivered(gen, end)  # late answer from the old connection
    assert m.unsent()[2:] == (["[相手] a", "[相手] b"], True)


def test_settings_round_trip_keeps_key_out_of_config(tmp_path):
    cfg_path, env = tmp_path / "config.toml", tmp_path / ".env"
    env.write_text("OTHER=1\nMEETING_ASSIST_API_KEY=old\n", encoding="utf-8")
    cfg = settings.load(cfg_path, env)  # missing file: all defaults
    assert cfg["window"]["close_to_tray"] and cfg["hermes"]["api_key"] == "old"
    cfg["context_files"] = ['C:\\notes\\a "b".md']
    cfg["hermes"]["profile"] = "work"
    settings.save(cfg_path, cfg)
    settings.save_key(env, "new")
    text = cfg_path.read_text(encoding="utf-8")
    assert "api_key" not in text and '"old"' not in text
    again = settings.load(cfg_path, env)
    assert again["context_files"] == ['C:\\notes\\a "b".md']
    assert again["hermes"]["profile"] == "work" and again["hermes"]["api_key"] == "new"
    assert env.read_text(encoding="utf-8").startswith("OTHER=1\n")


def test_server_address_can_be_typed_short():
    assert settings.server_url(" 192.168.1.30 ", 8766) == "http://192.168.1.30:8766"
    assert settings.server_url("gpu-pc:9000/", 8766) == "http://gpu-pc:9000"
    assert settings.server_url("http://127.0.0.1:8766", 8766) == "http://127.0.0.1:8766"
    assert settings.server_url("  ", 8766) == ""


def test_only_a_server_on_this_pc_is_started_by_the_app():
    assert all(map(settings.on_this_pc, ("http://127.0.0.1:8766", "http://localhost:8765", "")))
    assert not settings.on_this_pc("http://192.168.1.30:8766")
