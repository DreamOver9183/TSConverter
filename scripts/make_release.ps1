# 產生 GitHub Releases 用的 Online 與 Offline 兩種發佈包。
#
# Offline 包必須同時放入 ffmpeg.exe 與 ffprobe.exe。轉檔引擎會先用 ffprobe
# 探測檔案內容再決定策略，只放 ffmpeg 的話程式仍能運作，但會退化成「三段
# 全部盲試」，明顯變慢。

param(
    [string]$Version = "v2.0.0"
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot

$releaseRoot = Join-Path $projectRoot "release"
$workRoot = Join-Path $releaseRoot $Version
$onlineDir = Join-Path $workRoot "TSConverter_${Version}_Online"
$offlineDir = Join-Path $workRoot "TSConverter_${Version}_Offline"
$distExe = Join-Path $projectRoot "dist\TSConverter.exe"
$ffmpegZip = Join-Path $env:TEMP "tsconverter_ffmpeg_release.zip"
$extractDir = Join-Path $env:TEMP "tsconverter_ffmpeg_extract"
$ffmpegDownloadUrl = "https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/ffmpeg-master-latest-win64-gpl.zip"

$requiredTools = @("ffmpeg.exe", "ffprobe.exe")

Write-Host "[1/5] Build EXE" -ForegroundColor Cyan
powershell -ExecutionPolicy Bypass -File ".\scripts\build_exe.ps1"

if (-not (Test-Path -LiteralPath $distExe)) {
    throw "Build output not found: $distExe"
}

Write-Host "[2/5] Prepare release folders" -ForegroundColor Cyan
if (Test-Path -LiteralPath $workRoot) {
    Remove-Item -LiteralPath $workRoot -Recurse -Force
}
New-Item -ItemType Directory -Path $onlineDir -Force | Out-Null
New-Item -ItemType Directory -Path $offlineDir -Force | Out-Null

foreach ($dir in @($onlineDir, $offlineDir)) {
    Copy-Item -LiteralPath $distExe -Destination (Join-Path $dir "TSConverter.exe") -Force

    $endUserReadme = ".\docs\README_enduser.txt"
    if (Test-Path -LiteralPath $endUserReadme) {
        Copy-Item -LiteralPath $endUserReadme -Destination (Join-Path $dir "README.txt") -Force
    }

    # Offline 包會夾帶 GPL 授權的 FFmpeg，授權說明必須跟著走。
    if (Test-Path -LiteralPath ".\LICENSE") {
        Copy-Item -LiteralPath ".\LICENSE" -Destination (Join-Path $dir "LICENSE.txt") -Force
    }
}

Write-Host "[3/5] Download FFmpeg for the offline package" -ForegroundColor Cyan
Invoke-WebRequest -Uri $ffmpegDownloadUrl -OutFile $ffmpegZip

if (Test-Path -LiteralPath $extractDir) {
    Remove-Item -LiteralPath $extractDir -Recurse -Force
}
Expand-Archive -LiteralPath $ffmpegZip -DestinationPath $extractDir -Force

foreach ($tool in $requiredTools) {
    $found = Get-ChildItem -LiteralPath $extractDir -Recurse -Filter $tool |
        Where-Object { $_.FullName -match "\\bin\\$([regex]::Escape($tool))$" } |
        Select-Object -First 1

    if (-not $found) {
        throw "$tool not found after extraction"
    }

    Copy-Item -LiteralPath $found.FullName -Destination (Join-Path $offlineDir $tool) -Force
    Write-Host "  bundled $tool" -ForegroundColor DarkGray
}

Write-Host "[4/5] Create zip artifacts" -ForegroundColor Cyan
$onlineZip = Join-Path $releaseRoot "TSConverter_${Version}_Online.zip"
$offlineZip = Join-Path $releaseRoot "TSConverter_${Version}_Offline.zip"

foreach ($zip in @($onlineZip, $offlineZip)) {
    if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
}

Compress-Archive -Path "$onlineDir\*" -DestinationPath $onlineZip -Force
Compress-Archive -Path "$offlineDir\*" -DestinationPath $offlineZip -Force

Write-Host "[5/5] Done" -ForegroundColor Green
Write-Host "Online package : $onlineZip" -ForegroundColor Green
Write-Host "Offline package: $offlineZip" -ForegroundColor Green
Write-Host "Reminder: the offline package bundles GPL-licensed FFmpeg binaries." -ForegroundColor Yellow

if (Test-Path -LiteralPath $ffmpegZip) { Remove-Item -LiteralPath $ffmpegZip -Force }
if (Test-Path -LiteralPath $extractDir) { Remove-Item -LiteralPath $extractDir -Recurse -Force }
