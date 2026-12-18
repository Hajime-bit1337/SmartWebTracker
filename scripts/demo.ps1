$ErrorActionPreference = 'Stop'
Set-Location "$PSScriptRoot/.."
$env:PYTHONPATH = "$PWD/src"
$env:TELEGRAM_BOT_TOKEN = ''
$env:TELEGRAM_CHAT_ID = ''
$file = Join-Path ([System.IO.Path]::GetTempPath()) ("swt-" + [guid]::NewGuid().ToString() + ".sqlite3")
Write-Host "http://127.0.0.1:8765/"
& ./.venv/Scripts/python.exe -m smartwebtracker --db $file
