# Build dist\MeetingAssist\MeetingAssist.exe (one folder; one-file would unpack ~1 GB of CUDA DLLs on every start).
$ErrorActionPreference = 'Continue'
Set-Location $PSScriptRoot
$py = '.venv\Scripts\python.exe'
$uv = "$env:USERPROFILE\.local\bin\uv.exe"
& $uv pip install --python $py -r requirements.txt pyinstaller 2>&1 | Select-Object -Last 1
New-Item -ItemType Directory -Force build | Out-Null
& $py -c "from meeting_assist.tray import make_icon; make_icon(256).save('build/icon.ico', sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (256, 256)])"
$nv = '.venv\Lib\site-packages\nvidia'
& $py -m PyInstaller --noconfirm --onedir --windowed --name MeetingAssist `
    --icon build\icon.ico --collect-data soundcard --collect-data faster_whisper --collect-data sv_ttk `
    --collect-binaries ctranslate2 --hidden-import pystray._win32 `
    --add-binary "$nv\cublas\bin\*.dll;nvidia\cublas\bin" `
    --add-binary "$nv\cudnn\bin\*.dll;nvidia\cudnn\bin" `
    app.py 2>&1 | Select-Object -Last 3
$out = 'dist\MeetingAssist'
Copy-Item config.example.toml $out
# never overwrite settings the exe saved itself
foreach ($f in 'config.toml', '.env') { if ((Test-Path $f) -and -not (Test-Path "$out\$f")) { Copy-Item $f $out } }
"{0:N0} MB" -f ((Get-ChildItem -Recurse $out | Measure-Object Length -Sum).Sum / 1MB)
