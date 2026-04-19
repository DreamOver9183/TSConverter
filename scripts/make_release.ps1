param(
    [string]$Version = "v1.0.0"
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
$ffmpegDownloadUrl = "https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/ffmpeg-master-latest-win64-gpl.zip"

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

Copy-Item -LiteralPath $distExe -Destination (Join-Path $onlineDir "TSConverter.exe") -Force
Copy-Item -LiteralPath $distExe -Destination (Join-Path $offlineDir "TSConverter.exe") -Force

$endUserReadme = ".\docs\README_enduser.txt"
if (Test-Path -LiteralPath $endUserReadme) {
    Copy-Item -LiteralPath $endUserReadme -Destination (Join-Path $onlineDir "README.txt") -Force
    Copy-Item -LiteralPath $endUserReadme -Destination (Join-Path $offlineDir "README.txt") -Force
}

Write-Host "[3/5] Download FFmpeg for offline package" -ForegroundColor Cyan
Invoke-WebRequest -Uri $ffmpegDownloadUrl -OutFile $ffmpegZip

$extractDir = Join-Path $env:TEMP "tsconverter_ffmpeg_extract"
if (Test-Path -LiteralPath $extractDir) {
    Remove-Item -LiteralPath $extractDir -Recurse -Force
}
Expand-Archive -LiteralPath $ffmpegZip -DestinationPath $extractDir -Force

$ffmpegExe = Get-ChildItem -LiteralPath $extractDir -Recurse -Filter "ffmpeg.exe" |
    Where-Object { $_.FullName -match "\\bin\\ffmpeg.exe$" } |
    Select-Object -First 1

if (-not $ffmpegExe) {
    throw "ffmpeg.exe not found after extraction"
}

Copy-Item -LiteralPath $ffmpegExe.FullName -Destination (Join-Path $offlineDir "ffmpeg.exe") -Force

Write-Host "[4/5] Create zip artifacts" -ForegroundColor Cyan
$onlineZip = Join-Path $releaseRoot "TSConverter_${Version}_Online.zip"
$offlineZip = Join-Path $releaseRoot "TSConverter_${Version}_Offline.zip"

if (Test-Path -LiteralPath $onlineZip) { Remove-Item -LiteralPath $onlineZip -Force }
if (Test-Path -LiteralPath $offlineZip) { Remove-Item -LiteralPath $offlineZip -Force }

Compress-Archive -Path "$onlineDir\*" -DestinationPath $onlineZip -Force
Compress-Archive -Path "$offlineDir\*" -DestinationPath $offlineZip -Force

Write-Host "[5/5] Done" -ForegroundColor Green
Write-Host "Online package : $onlineZip" -ForegroundColor Green
Write-Host "Offline package: $offlineZip" -ForegroundColor Green

if (Test-Path -LiteralPath $ffmpegZip) {
    Remove-Item -LiteralPath $ffmpegZip -Force
}
if (Test-Path -LiteralPath $extractDir) {
    Remove-Item -LiteralPath $extractDir -Recurse -Force
}
