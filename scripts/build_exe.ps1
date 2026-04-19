$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot

Write-Host "[1/4] Check Python" -ForegroundColor Cyan
python --version

Write-Host "[2/4] Install or update PyInstaller" -ForegroundColor Cyan
python -m pip install --upgrade pip pyinstaller

Write-Host "[3/4] Build EXE" -ForegroundColor Cyan
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "TSConverter" --icon "assets\favicon.ico" "src\app.py"

Write-Host "[4/4] Done" -ForegroundColor Green
Write-Host "Output: dist\TSConverter.exe" -ForegroundColor Green
Write-Host "Note: The app can auto-download FFmpeg on first run (internet required)." -ForegroundColor Yellow
