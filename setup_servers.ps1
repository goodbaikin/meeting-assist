# Set up the speech and judge servers inside the app folder (default dist\MeetingAssist):
#   runtime\  a Python venv with torch (CUDA), transformers and peft
#   models\   Hugging Face cache: Cohere Transcribe 2.0, the judge's base model, faster-whisper large-v3-turbo
# and point config.toml at them. The judge also needs a LoRA adapter in models\judge-adapter (judge\train.py).
param([string]$App = "$PSScriptRoot\dist\MeetingAssist")
$ErrorActionPreference = 'Continue'
$uv = "$env:USERPROFILE\.local\bin\uv.exe"
$py = "$App\runtime\Scripts\python.exe"
if (-not (Test-Path $py)) { & $uv venv --python 3.12 "$App\runtime" }
& $uv pip install --python $py -r "$PSScriptRoot\judge\requirements.txt" 2>&1 | Select-Object -Last 1
for ($i = 1; $i -le 5; $i++) {  # last, because the packages above may have pulled the CPU build from PyPI
  & $uv pip install --python $py --reinstall-package torch torch --index-url https://download.pytorch.org/whl/cu128 2>&1 | Select-Object -Last 1
  if ($LASTEXITCODE -eq 0) { break }
}
& $py -c "import torch; assert torch.cuda.is_available(), 'torch has no CUDA'; print('torch', torch.__version__)"
$env:HF_HOME = "$App\models"
for ($i = 1; $i -le 5; $i++) {  # large downloads get cut off; snapshot_download resumes
  & $py -c "from huggingface_hub import snapshot_download as d; [d(m) for m in ('CohereLabs/cohere-transcribe-2.0', 'kizuna-intelligence/sarashina2.2-3b-onepass-judge-ja', 'mobiuslabsgmbh/faster-whisper-large-v3-turbo')]; print('models ok')"
  if ($LASTEXITCODE -eq 0) { break }
}
$configure = @'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from meeting_assist import settings
app = Path(sys.argv[2])
cfg = settings.load(app / "config.toml", app / ".env")
py = '"{app}\\runtime\\Scripts\\python.exe"'
cfg["audio"].update(asr_url="http://127.0.0.1:8766", asr_command=py + ' "{app}\\asr\\server.py" cohere')
cfg["judge"].update(url="http://127.0.0.1:8765",
                    command=py + ' "{app}\\judge\\server.py" --adapter "{app}\\models\\judge-adapter"')
settings.save(app / "config.toml", cfg)
print("config.toml updated")
'@
$tmp = New-TemporaryFile
Set-Content -Path $tmp -Value $configure -Encoding UTF8
& $py $tmp.FullName $PSScriptRoot $App
Remove-Item $tmp
if (-not (Test-Path "$App\models\judge-adapter")) { 'no judge adapter yet: train one into models\judge-adapter (README, Question judge)' }
