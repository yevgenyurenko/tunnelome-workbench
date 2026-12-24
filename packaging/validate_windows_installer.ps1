# Reusable Windows installer validation helper (Task 12A-F)
# Fixes the PowerShell /api/datasets/synthetic summary parsing issue noted in 12B-Pilot audit.
param(
    [Parameter(Mandatory = $true)][string]$InstallerExe,
    [Parameter(Mandatory = $true)][string]$InstallDir,
    [string]$StateDir = (Join-Path $env:TEMP "tunnelome_win_val_state"),
    [int]$Port = 18420
)
$ErrorActionPreference = "Stop"

Write-Host "Installer: $InstallerExe"
Write-Host "InstallDir: $InstallDir"
Write-Host "StateDir: $StateDir (preserved across reinstall/uninstall)"

$pyw = Join-Path $InstallDir "runtime\python\pythonw.exe"
$py = Join-Path $InstallDir "runtime\python\python.exe"
$launcher = Join-Path $InstallDir "packaging\desktop_launcher.py"

$env:TUNNELOME_STATE_DIR = $StateDir
$env:TUNNELOME_NO_BROWSER = "1"
$env:TUNNELOME_NO_DIALOGS = "1"

$coreValidator = Join-Path $InstallDir "packaging\validate_bundled_core.py"
$coreManifest = Join-Path $InstallDir "examples\synthetic_ensemble\manifest.json"
$coreOutput = & $py $coreValidator $coreManifest 2>&1
if ($LASTEXITCODE -ne 0) {
    throw "BUNDLED_PYTHON_CORE_CHECK failed: $($coreOutput -join [Environment]::NewLine)"
}
Write-Host "BUNDLED_PYTHON_CORE_CHECK=$coreOutput"

$syn = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/datasets/synthetic" -TimeoutSec 10
# Actual /api/datasets/synthetic response nests metrics under .analysis and metadata under .dataset
$datasetId = $syn.dataset.id
$schemaVer = $syn.analysis.schema_version
$tunnelCount = $syn.analysis.tunnel_count
$qcStatus = $syn.analysis.qc.status
Write-Host "Synthetic dataset: id=$datasetId schema_version=$schemaVer tunnel_count=$tunnelCount qc=$qcStatus"
if (-not $datasetId -or $schemaVer -ne "1.1" -or $tunnelCount -ne 2 -or $qcStatus -ne "pass") {
    throw "Unexpected synthetic dataset payload: id=$datasetId schema=$schemaVer tunnels=$tunnelCount qc=$qcStatus"
}
