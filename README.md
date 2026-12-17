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
uv pip install --python .venv\Scripts\python.exe faster-whisper soundcard numpy nvidia-cublas-cu12 nvidia-cudnn-cu12
copy config.example.toml config.toml
# .env: MEETING_ASSIST_API_KEY=<Hermes API_SERVER_KEY>
```

## Build the exe

`powershell -ExecutionPolicy Bypass -File build.ps1` produces
`dist\MeetingAssist\MeetingAssist.exe` (about 2 GB, mostly CUDA DLLs) and copies
`config.toml` and `.env` next to it. The Whisper model is downloaded to the
Hugging Face cache on first start, not bundled.

## Use

Run `MeetingAssist.exe` (or `start.bat` from source). Startup takes 30-70
seconds while the Whisper model loads.

| Button | Key | Action |
|---|---|---|
| 回答 | Ctrl+Alt+Q | Draft an answer to the latest question now |
| 聞き取り | | Pause / resume listening (paused audio is discarded) |
| 自動回答 | Ctrl+Alt+A | Toggle automatic answers |
| | Ctrl+Alt+H | Minimise to the taskbar |

Each run opens one Hermes session and sends only the transcript added since
the previous request, so earlier context stays in the prompt cache. Transcripts
are saved under `logs/`, status changes and errors under `logs/app.log` (the
window cannot be screenshotted and the exe has no console). Use headphones:
without them your microphone also picks up the remote side.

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
