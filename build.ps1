# Build dist\MeetingAssist\MeetingAssist.exe (one folder; one-file would unpack ~1 GB of CUDA DLLs on every start).
$ErrorActionPreference = 'Continue'
Set-Location $PSScriptRoot
$py = '.venv\Scripts\python.exe'
$uv = "$env:USERPROFILE\.local\bin\uv.exe"
& $uv pip install --python $py pyinstaller 2>&1 | Select-Object -Last 1
$nv = '.venv\Lib\site-packages\nvidia'
& $py -m PyInstaller --noconfirm --onedir --windowed --name MeetingAssist `
    --collect-data soundcard --collect-data faster_whisper --collect-binaries ctranslate2 `
    --add-binary "$nv\cublas\bin\*.dll;nvidia\cublas\bin" `
    --add-binary "$nv\cudnn\bin\*.dll;nvidia\cudnn\bin" `
    app.py 2>&1 | Select-Object -Last 3
$out = 'dist\MeetingAssist'
Copy-Item config.example.toml $out
foreach ($f in 'config.toml', '.env') { if (Test-Path $f) { Copy-Item $f $out } }
"{0:N0} MB" -f ((Get-ChildItem -Recurse $out | Measure-Object Length -Sum).Sum / 1MB)
