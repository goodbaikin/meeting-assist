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
sentence-ending rule. On one real 80-minute screen-sharing meeting (12
utterances addressed to me), the sentence-ending rule caught 7 with 25 false
alarms; the judge, trained only on synthetic transcripts, caught 7 with 1 false
alarm at threshold 0.3. The untrained judge did no better than the rule.

Training data: `python -m meeting_assist.label logs/<meeting>.txt [config] [.env]`
asks Claude (through Hermes) to label a finished meeting, writing
`<meeting>.labels.jsonl`; then, with `HF_HOME` set to the app's `models\`,
`runtime\Scripts\python.exe judge\train.py --out models\judge-adapter --val val.jsonl train.jsonl ...`
(about 40 minutes on an RTX 5080).

## Speech server

`asr/server.py` serves a speech model to the app over HTTP. With
`audio.asr_url` set, the app sends each utterance there instead of loading
Whisper; if a request fails, that utterance goes to Whisper, loaded on first use.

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
