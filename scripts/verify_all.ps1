$ErrorActionPreference = "Stop"
$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"
$VenvDir = Join-Path $BackendDir ".venv"
$PythonExe = Join-Path $VenvDir "Scripts\python.exe"
$Failures = 0

function Invoke-Check {
    param([string]$Label, [scriptblock]$Action)
    Write-Host "`n==> $Label"
    $global:LASTEXITCODE = 0
    try {
        & $Action
        if ($LASTEXITCODE -ne $null -and $LASTEXITCODE -ne 0) { throw "Exit code $LASTEXITCODE" }
        Write-Host "PASS: $Label" -ForegroundColor Green
    }
    catch {
        Write-Host "FAIL: $Label — $_" -ForegroundColor Red
        $script:Failures++
    }
}

Set-Location $RootDir
Invoke-Check "Create/use backend virtual environment" {
    if (-not (Test-Path $PythonExe)) { python -m venv $VenvDir }
    if (-not (Test-Path $PythonExe)) { throw "Virtual environment Python was not created." }
}
if (-not (Test-Path $PythonExe)) { throw "Backend Python environment is unavailable; cannot continue." }

Invoke-Check "Install backend requirements" { & $PythonExe -m pip install -r (Join-Path $BackendDir "requirements.txt") }
Invoke-Check "Run backend pytest suite" { Push-Location $BackendDir; try { & $PythonExe -m pytest -q } finally { Pop-Location } }
Invoke-Check "Install frontend dependencies" { Push-Location $FrontendDir; try { npm ci } finally { Pop-Location } }
Invoke-Check "Build frontend" { Push-Location $FrontendDir; try { npm run build } finally { Pop-Location } }
Invoke-Check "In-process API acceptance flow" { & $PythonExe (Join-Path $BackendDir "scripts\verify_e2e.py") }
Invoke-Check "Regenerate Postman collection" { Push-Location $BackendDir; try { & $PythonExe "scripts\export_postman.py" } finally { Pop-Location } }
Invoke-Check "Postman collection matches committed file" {
    git -C $RootDir diff --exit-code HEAD -- docs/postman_collection.json
}

if ($Failures -gt 0) {
    Write-Host "`nRelease verification finished with $Failures failed check(s)." -ForegroundColor Red
    exit 1
}
Write-Host "`nPASS: all release verification checks passed." -ForegroundColor Green
