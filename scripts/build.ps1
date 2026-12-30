# Builds Leaf.exe and checks it. One command does everything:
#   .\pack            (or double-click pack.cmd)
#   .\pack -Test      also run the unit and front-end tests first
#   .\pack -NoSmoke   skip the packaged smoke test
# A running Leaf.exe is renamed aside first (Windows allows renaming a running
# exe); if the build or the smoke test fails, the previous Leaf.exe is restored.
param([switch]$Test, [switch]$NoSmoke)

$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $taskRoot
$started = Get-Date
function Write-Step($text) { Write-Host "==> $text" -ForegroundColor Cyan }
function Invoke-Native($what, [scriptblock]$command) {
  & $command
  if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)." }
}

foreach ($required in 'data\dictionary.sqlite3', 'data\learner.sqlite3') {
  if (-not (Test-Path -LiteralPath (Join-Path $taskRoot $required))) { throw "Missing $required" }
}

python -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('PyInstaller') else 1)"
if ($LASTEXITCODE -ne 0) {
  Write-Step 'Installing PyInstaller'
  Invoke-Native 'Installing PyInstaller' { python -m pip install -r scripts/build-requirements.txt }
}

if ($Test) {
  Write-Step 'Running unit tests'
  Invoke-Native 'Unit tests' { python -m unittest discover -s tests }
  Write-Step 'Running front-end tests'
  Invoke-Native 'Front-end tests' { node --test tests/test_requests.cjs tests/test_study.cjs tests/test_reading.cjs tests/test_window.cjs tests/test_wheel.cjs }
}

$exe = Join-Path $taskRoot 'Leaf.exe'
$previous = $null
if (Test-Path -LiteralPath $exe) {
  $previous = Join-Path $taskRoot ('Leaf.old-{0:yyyyMMdd-HHmmss}.exe' -f (Get-Date))
  Move-Item -LiteralPath $exe -Destination $previous
}
function Restore-Previous {
  if ($previous -and (Test-Path -LiteralPath $previous)) {
    if (Test-Path -LiteralPath $exe) { Move-Item -LiteralPath $exe -Destination (Join-Path $taskRoot 'Leaf.failed.exe') -Force }
    Move-Item -LiteralPath $previous -Destination $exe
    Write-Host 'Restored the previous Leaf.exe.' -ForegroundColor Yellow
  }
}

try {
  Write-Step 'Packaging Leaf.exe'
  $env:PYTHONPATH = Join-Path $taskRoot 'vendor'
  Invoke-Native 'Collecting the web files' { python scripts/pack_web.py }
  Invoke-Native 'Writing the version' { python scripts/version_info.py }
  # Small files travel inside Leaf.exe. The two large dictionaries (about 180 MB)
  # stay in the data folder next to Leaf.exe, so launching does not unpack them
  # to a temporary folder every time.
  $addData = foreach ($item in 'build\web;web', 'extension;extension', 'data\manifest.json;data', 'data\insights.json;data', 'licenses;licenses', 'icons\leaf.ico;icons',
                               'definitions\core.json;definitions', 'definitions\variants.json;definitions', 'definitions\gist.json;definitions') {
    $source, $target = $item -split ';'
    '--add-data'; ((Join-Path $taskRoot $source) + ';' + $target)
  }
  Invoke-Native 'Packaging' {
    python -m PyInstaller --noconfirm --log-level WARN --windowed --onefile --name Leaf --icon (Join-Path $taskRoot 'icons\leaf.ico') --version-file (Join-Path $taskRoot 'build\version.txt') --distpath $taskRoot `
      --workpath (Join-Path $taskRoot 'build') --specpath (Join-Path $taskRoot 'build') --paths (Join-Path $taskRoot 'vendor') `
      --hidden-import fsrs --exclude-module fsrs.optimizer --exclude-module torch --exclude-module pandas --exclude-module numpy `
      @addData (Join-Path $taskRoot 'server\app.py')
  }
  if (-not $NoSmoke) {
    Write-Step 'Smoke-testing the packaged Leaf.exe on disposable data'
    Invoke-Native 'Smoke test' { python tests/packaged_smoke.py }
  }
} catch {
  Restore-Previous
  Write-Host "FAILED: $($_.Exception.Message)" -ForegroundColor Red
  exit 1
}

# Old copies that are still running stay locked; they are removed on a later build.
Get-ChildItem -LiteralPath $taskRoot -Filter 'Leaf.old-*.exe' | ForEach-Object {
  try { Remove-Item -LiteralPath $_.FullName -Force -ErrorAction Stop } catch {}
}
$seconds = [int]((Get-Date) - $started).TotalSeconds
Write-Host "Built Leaf.exe in $seconds s. Keep it next to the data folder; close and reopen Leaf to use it." -ForegroundColor Green
