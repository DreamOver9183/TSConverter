# 把 TSConverter 打包成單一 exe。
#
# 注意：customtkinter 與 tkinterdnd2 都帶有 PyInstaller 無法自動偵測的資源
# （主題 JSON、tcl 擴充），少了 --collect-all 打包出來的 exe 會在啟動時崩潰。

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot

Write-Host "[1/4] Check Python" -ForegroundColor Cyan
python --version

Write-Host "[2/4] Install build dependencies" -ForegroundColor Cyan
python -m pip install --upgrade pip
python -m pip install --upgrade pyinstaller customtkinter tkinterdnd2

Write-Host "[3/4] Build EXE" -ForegroundColor Cyan
python -m PyInstaller `
    --noconfirm --clean --onefile --windowed `
    --name "TSConverter" `
    --icon "assets\favicon.ico" `
    --collect-all customtkinter `
    --collect-all tkinterdnd2 `
    --paths "src" `
    --exclude-module pytest `
    --exclude-module numpy `
    --exclude-module PIL `
    "src\tsconverter\__main__.py"

if (-not (Test-Path -LiteralPath "dist\TSConverter.exe")) {
    throw "Build finished but dist\TSConverter.exe is missing"
}

$sizeMb = [math]::Round((Get-Item "dist\TSConverter.exe").Length / 1MB, 1)

Write-Host "[4/4] Done" -ForegroundColor Green
Write-Host "Output: dist\TSConverter.exe ($sizeMb MB)" -ForegroundColor Green
Write-Host "Note: the app downloads ffmpeg.exe and ffprobe.exe on first run if they are missing." -ForegroundColor Yellow
