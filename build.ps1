# Build MeetingAssist.exe and install it into dist\MeetingAssist (one folder; one-file would unpack ~1 GB of
# CUDA DLLs on every start). The install replaces only the program files, so models\, runtime\ (the servers'
# venv), logs\, config.toml and .env in that folder survive. A running app is stopped first.
$ErrorActionPreference = 'Continue'
Set-Location $PSScriptRoot
$py = '.venv\Scripts\python.exe'
$uv = "$env:USERPROFILE\.local\bin\uv.exe"
& $uv pip install --python $py -r requirements.txt pyinstaller 2>&1 | Select-Object -Last 1
New-Item -ItemType Directory -Force build | Out-Null
& $py -c "from meeting_assist.tray import make_icon; make_icon(256).save('build/icon.ico', sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (256, 256)])"
$nv = '.venv\Lib\site-packages\nvidia'
# PyInstaller empties its output folder, so it must not write into the installed one
& $py -m PyInstaller --noconfirm --onedir --windowed --name MeetingAssist --distpath build\dist --workpath build\work `
    --icon build\icon.ico --collect-data soundcard --collect-data faster_whisper --collect-data sv_ttk `
    --collect-binaries ctranslate2 --hidden-import pystray._win32 `
    --add-binary "$nv\cublas\bin\*.dll;nvidia\cublas\bin" `
    --add-binary "$nv\cudnn\bin\*.dll;nvidia\cudnn\bin" `
    app.py 2>&1 | Select-Object -Last 1
if (-not (Test-Path build\dist\MeetingAssist\MeetingAssist.exe)) { 'build failed'; exit 1 }
$out = 'dist\MeetingAssist'
Get-Process MeetingAssist -ErrorAction SilentlyContinue | Stop-Process -Force
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match '(judge|asr)\\server\.py' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep 2
New-Item -ItemType Directory -Force $out | Out-Null
Remove-Item "$out\_internal", "$out\asr", "$out\judge" -Recurse -Force -ErrorAction SilentlyContinue
Copy-Item build\dist\MeetingAssist\* $out -Recurse -Force
Copy-Item asr, judge $out -Recurse -Force
Get-ChildItem $out\asr, $out\judge -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
Copy-Item config.example.toml $out
# never overwrite settings the exe saved itself
foreach ($f in 'config.toml', '.env') { if ((Test-Path $f) -and -not (Test-Path "$out\$f")) { Copy-Item $f $out } }
"installed in $out"
