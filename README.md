# meeting-assist

Live meeting helper for Windows. It transcribes the remote side of a Zoom call
(speaker loopback) and your microphone with faster-whisper on the local GPU,
and when the other side asks a question it streams a suggested answer from a
Hermes profile into a small always-on-top window. The window is excluded from
screen capture, so it does not appear when you share your screen.

Requirements: Windows 10 2004 or later (for capture exclusion), an NVIDIA GPU
with CUDA 12, and a reachable [Hermes Agent](https://github.com/NousResearch/hermes-agent)
API server. Answers come from the Hermes profile set in `config.toml`.

## Setup (once)

```powershell
cd $env:USERPROFILE\workspace\meeting-assist
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

Everything else is set in the 設定 tab: Hermes URL, profile and API key, audio
devices, speech model, context files, theme, always-on-top, capture exclusion and close-to-tray. It writes
`config.toml` next to the app and the key to `.env` (`config.example.toml`
documents the fields).

## Build the exe

`powershell -ExecutionPolicy Bypass -File build.ps1` builds the exe (about 2 GB,
mostly CUDA DLLs) and installs it into `dist\MeetingAssist`, stopping a running
app first. Only the program files are replaced: `models\`, `runtime\`, `logs\`,
`config.toml` and `.env` in that folder are kept, and `config.toml` and `.env`
from the repo are copied only if the folder has none.

Everything the app runs on lives in that one folder. Models go to
`models\` (the app sets `HF_HOME` there; Whisper downloads on first start), and
`powershell -ExecutionPolicy Bypass -File setup_servers.ps1` adds the speech and
judge servers: a venv in `runtime\`, their models in `models\`, and the
`config.toml` entries that start them (`{app}` in a command stands for the
folder).

## Use

Run `MeetingAssist.exe` (or `start.bat` from source). Startup takes 30-70
seconds while the Whisper model loads.

| Control | Key | Action |
|---|---|---|
| 回答する | Ctrl+Alt+Q | Draft an answer to the latest question now |
| text box | Enter | Ask a typed question or leave a note in the same session (works while listening is paused) |
| 聞き取り switch | tray menu | Pause / resume listening (paused audio is discarded) |
| 新しい会議 | | Start a new session and transcript file (restarting the app does the same) |
| 自動回答 switch | Ctrl+Alt+A | Toggle automatic answers |
| close button | Ctrl+Alt+H | Hide to the notification area (or the taskbar if close-to-tray is off) |

Double-click the tray icon to bring the window back; quit from its menu.
Starting the app again while it runs only brings its window to the front.

Each meeting gets one Hermes session, opened on the first answer request. Each
request sends only the transcript added since the last delivered one, so earlier
context stays in the prompt cache; a failed request is resent in full next
time. A silence never ends a meeting, however long, so notes typed beforehand
stay in effect; press 新しい会議 or restart the app to start the next one. The
profile answers from the conversation when it can and uses its tools only to
look something up, so before a meeting you can type a file or session ID to
read. Sessions use the
source `meeting-assist`; exclude it from any job that mines sessions into
long-term memory, because the transcript is sent as user messages. Transcripts
are saved under `logs/`, status changes and errors under `logs/app.log` (the
window cannot be screenshotted and the exe has no console). Use headphones:
without them your microphone also picks up the remote side.

The 聞き取り switch is remembered across restarts, so a restart after the
meeting does not start transcribing whatever is playing. With
`audio.save_audio = true` each utterance is also kept as a WAV under
`logs/<meeting>/` with `manifest.tsv` (file, speaker, transcript), for comparing
speech models on real meetings later.

## Question judge

Automatic answers fire only when the remote side addresses me. The default rule
looks at sentence endings (`detect.py`), which also fires on the remote side
thinking aloud while sharing a screen. `judge/` holds a better option: a LoRA on
[sarashina2.2-3b-onepass-judge-ja](https://huggingface.co/kizuna-intelligence/sarashina2.2-3b-onepass-judge-ja)
that reads the last eight lines and returns the probability that the latest
remote line asks me something. It runs as a local server (4-bit, about 3 GB of
VRAM, about 90 ms per line) that `setup_servers.ps1` configures; it loads the
adapter from `models\judge-adapter`. If the server is unreachable the app falls back to the
sentence-ending rule.

The remote side of a group call is one mixed channel, so the judge is also told
how others address me (`my_name`, 自分の名前 in the 設定 tab). List the forms
speech recognition turns the name into as well, separated by 、: a question to a
misheard name otherwise counts as one to somebody else. On three real
meetings never used for training (one one-to-one, two group calls, 1,391 judged
lines, 29 of them addressed to me):

| | Caught | False alarms |
|---|---|---|
| sentence-ending rule | 16 | 87 |
| judge, trained mostly on one-to-one meetings (threshold 0.3) | 15 | 24 |
| judge, with group meetings and my name (threshold 0.05) | 19 | 10 |

The judge sees one line at a time, so it misses most of a conversation I am
part of: in a 17-minute report to my boss it caught 4 of 18 questions. While I
have spoken within the last eight lines, the app therefore also asks Hermes
whenever the remote side pauses for a second, and Hermes may decline
("（待ち）"), which leaves the previous answer on screen. Replaying that report,
14 of the 18 got an answer, about 2.5 s after the pause; in a group call I only
listened to, 14 pauses produced one extra answer. Every automatic request may be
declined, so false alarms of the judge are filtered too; the button and
Ctrl+Alt+Q always answer.

Requests that are not phrased as questions, do not name me and come when I have
not spoken for a while are still missed.
The threshold comes from the validation set of synthetic meetings; probabilities
are not calibrated, so take it from `train.py`'s output after each training.

Training data: `python -m meeting_assist.label logs/<meeting>.txt [config] [.env]`
asks Claude (through Hermes) to label a finished meeting, writing
`<meeting>.labels.jsonl`; then, with `HF_HOME` set to the app's `models\`,
`runtime\Scripts\python.exe judge\train.py --out models\judge-adapter --val val.jsonl train.jsonl ...`
(about 40 minutes on an RTX 5080).

## Speech server

`asr/server.py` serves a speech model to the app over HTTP. With
`audio.asr_url` set, the app sends each utterance there instead of loading
Whisper; if a request fails, that utterance goes to Whisper, loaded on first use.

Both servers can run on another PC, to keep this one's GPU free. Install the app
and its servers there too (`setup_servers.ps1 -ServerOnly`, optionally with
`-AsrModel`) and run `MeetingAssist.exe --server`: it starts the servers of its
`config.toml` for the whole network, without a window or recording, and has a
tray icon to quit; their output goes to `logs\server.log`. On this PC enter the
address (`192.168.1.30` is enough) under サーバー in the 設定 tab. The app starts
only servers on 127.0.0.1 itself. There is
no login and the audio travels unencrypted, so use a trusted network and let the
firewall admit only this PC to ports 8765 and 8766 (dismissing the Windows
firewall prompt creates Block rules for `python.exe`, which outrank any Allow
rule; delete them). Measured on an RTX 5080 with
the driver's share included, the judge takes 3.2 GB, Cohere 2B 4.6 GB and Nano
1.4 GB (`-AsrModel CohereLabs/cohere-transcribe-2.0-nano`).

`--q4` at the end of `asr_command` loads Cohere 2B in 4 bits (1.7 GB before the
driver's share). On 375 utterances of a real meeting its text differed from the
full 2B by 3.0%, Nano's by 14.4%, mostly for the worse. It sometimes repeats one
word until the length limit; the server then transcribes the utterance again with
repetition blocked. On an RTX 4070 SUPER shared with a running game it takes 1.5 s
for 5 s of speech and 5 to 6 s for 23 s.

```powershell
# Cohere Transcribe 2 (what setup_servers.ps1 configures)
python asr\server.py cohere
# Haas-ja-v1.5 on the CPU: a venv with onnxruntime numpy soundfile tokenizers, a checkout of
# https://github.com/third-intelligence/Haas-ASR and the Haas-ja-v1.5-int8 folder of
# third-intelligence/Haas-ja-v1.5-ONNX. audio.words ("written=reading") is its custom vocabulary.
python asr\server.py haas --haas-repo <Haas-ASR dir> --model <Haas-ja-v1.5-int8 dir>
```

Measured on [ADLIB devterm](https://huggingface.co/datasets/holotherapper/adlib-devterm)
(247 real Japanese utterances dense with software terms) on an RTX 5080 /
Ryzen 5 9600X. Reading CER turns both sides into katakana first, so writing a
term in English or katakana is not an error; "terms" counts a term as heard if
its English form or a katakana reading appears.

| Model | Reading CER | Terms | Per utterance | GPU memory |
|---|---|---|---|---|
| Cohere Transcribe 2.0 (2B) | 8.0% | 86.3% | 0.41 s | 4.1 GB |
| Whisper large-v3-turbo | 8.5% | 84.9% | | ~2 GB |
| Cohere Transcribe 2.0 Nano | 8.7% | 82.8% | 0.23 s | 0.9 GB |
| Haas-ja-v1.5 (CPU) | 10.4% | 76.0% | 0.15 s | 0 |

With half of each utterance's terms plus 30 unrelated terms registered, Haas
heard 86% of the registered terms (78% without), but wrote an unrelated
registered term into 22 transcripts. On casual speech (88 utterances of a live
stream, judged by eye) Haas and Cohere 2B both fixed most of what Whisper
garbled and invented nothing over laughter or music. Cohere 2B is the default:
best on technical terms and close to the best on everyday speech.

## Speech model

`large-v3-turbo` without a prompt hint was the most accurate of the models
tried on 60 ReazonSpeech clips, scoring only the reference span so neighbouring
speech in a clip is not counted:

| Model | CER | Time for 60 clips |
|---|---|---|
| large-v3-turbo | 6.1% | 20 s |
| kotoba-whisper-v2.0 | 7.6% | 16 s |
| Qwen3-ASR-1.7B | 10.1% | 87 s |
| Qwen3-ASR-0.6B | 12.6% | 91 s |

large-v3 inserted text that was not spoken and took 2.7x as long as turbo.
Whisper turns pure noise into "ありがとうございました", so each utterance is first
checked with Silero VAD and skipped when it holds no voice. Using VAD only as a
gate keeps the CER at 6.1%; trimming with `vad_filter` raised it to 6.6%.

## Tests

```sh
uv run --no-project --with numpy --with pytest python -m pytest -q tests
```

## License

MIT
