# Ocean Code CLI — one-command installer (Windows PowerShell).
#   irm https://huggingface.co/cipherxsnier/ocean-code/resolve/main/install.ps1 | iex
# Pure-Python (stdlib only) — no pip packages needed. Downloads every file from the public Hugging Face repo.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$repo = "cipherxsnier/ocean-code"
$dir  = Join-Path $env:USERPROFILE "ocean-code"
$ok = [char]0x2713

Write-Host ""
Write-Host "  Ocean Code CLI installer" -ForegroundColor Cyan
Write-Host ""

# 1) Python (stdlib only; 3.9+)
$py = $null
foreach ($c in "python", "python3", "py") { if (Get-Command $c -ErrorAction SilentlyContinue) { $py = $c; break } }
if (-not $py) {
  Write-Host "  Python not found; installing via winget..." -ForegroundColor Yellow
  try { winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements | Out-Null } catch {}
  $env:PATH = [Environment]::GetEnvironmentVariable("PATH","Machine") + ";" + [Environment]::GetEnvironmentVariable("PATH","User")
  foreach ($c in "python", "python3", "py") { if (Get-Command $c -ErrorAction SilentlyContinue) { $py = $c; break } }
}
if (-not $py) { Write-Host "  Could not find/install Python. Get it from https://python.org then re-run." -ForegroundColor Red; return }
Write-Host "  $ok Python: $(& $py --version 2>&1)" -ForegroundColor Green

# 2) download every file in the repo from Hugging Face
New-Item -ItemType Directory -Force $dir | Out-Null
$files = (Invoke-RestMethod "https://huggingface.co/api/models/$repo").siblings.rfilename
Write-Host "  Downloading $($files.Count) files..." -ForegroundColor Gray
foreach ($f in $files) {
  $dest = Join-Path $dir $f
  New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
  Invoke-WebRequest "https://huggingface.co/$repo/resolve/main/$f" -OutFile $dest
}
Write-Host "  $ok Downloaded to $dir" -ForegroundColor Green

# 3) 'ocean' launchers for cmd.exe and PowerShell
Set-Content (Join-Path $dir "ocean.cmd") -Encoding ASCII -Value "@echo off`r`nset PYTHONIOENCODING=utf-8`r`n$py `"%~dp0ocean_code.py`" %*"
Set-Content (Join-Path $dir "ocean.ps1") -Encoding UTF8  -Value "`$env:PYTHONIOENCODING='utf-8'; & $py `"`$PSScriptRoot\ocean_code.py`" `$args"

# 3b) pull in your open-licensed Claude Code skills (RunPod toolset, etc.) if you have them
try { & $py (Join-Path $dir "ocean_code.py") --import-claude 2>$null | ForEach-Object { Write-Host "  $_" -ForegroundColor Gray } } catch {}

# 4) put it on PATH (user), for new terminals
$userPath = [Environment]::GetEnvironmentVariable("PATH","User")
if ($userPath -notlike "*$dir*") { [Environment]::SetEnvironmentVariable("PATH", "$userPath;$dir", "User") }
$env:PATH += ";$dir"

Write-Host ""
Write-Host "  $ok Ocean Code installed." -ForegroundColor Green
Write-Host "    Open a NEW terminal and run:  ocean" -ForegroundColor Cyan
Write-Host "    Unlock the fast model:        ocean   then  /router nvidia nvapi-YOURKEY" -ForegroundColor Gray
Write-Host ""
