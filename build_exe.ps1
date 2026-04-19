$ErrorActionPreference = "Stop"

Set-Location -LiteralPath $PSScriptRoot

Write-Host "[1/4] 檢查 Python" -ForegroundColor Cyan
python --version

Write-Host "[2/4] 安裝/更新 PyInstaller" -ForegroundColor Cyan
python -m pip install --upgrade pip pyinstaller

Write-Host "[3/4] 開始打包" -ForegroundColor Cyan
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "TS快速轉檔器" --icon "favicon.ico" "app.py"

Write-Host "[4/4] 完成" -ForegroundColor Green
Write-Host "輸出位置: dist\TS快速轉檔器.exe" -ForegroundColor Green
Write-Host "提醒: 程式可在首次執行時自動下載 FFmpeg（需網路）。" -ForegroundColor Yellow
