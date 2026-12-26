# Builds dist\Kenbun-v<version>.zip: the files a new user needs, and nothing personal.
# Usage:  powershell -ExecutionPolicy Bypass -File build_release.ps1

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$version = (Select-String -Path "$root\meeting_notes.py" -Pattern '^__version__ = "(.+)"').Matches[0].Groups[1].Value

$files = @(
    "meeting_notes.py", "Setup Kenbun.bat", "Start Kenbun.bat", "HOW TO SET UP.txt",
    "README.md", "CHANGELOG.md", "requirements.txt", "requirements-gpu.txt", ".env.example",
    "assets\kenbun.ico", "assets\kenbun.svg"
)

$stage = Join-Path $env:TEMP "kenbun_build\Kenbun"
Remove-Item -Recurse -Force (Split-Path $stage) -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force "$stage\assets" | Out-Null
foreach ($f in $files) { Copy-Item (Join-Path $root $f) (Join-Path $stage $f) }

New-Item -ItemType Directory -Force "$root\dist" | Out-Null
$zip = "$root\dist\Kenbun-v$version.zip"
Compress-Archive -Path $stage -DestinationPath $zip -Force
Remove-Item -Recurse -Force (Split-Path $stage)
Write-Host "Built $zip"
