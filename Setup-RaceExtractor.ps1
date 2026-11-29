[CmdletBinding()]
param(
    [string]$PythonCommand = 'python',
    [string]$Wheelhouse
)
$ErrorActionPreference = 'Stop'

$venv = Join-Path $PSScriptRoot '.venv'
$python = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    & $PythonCommand -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'Unable to create .venv. Install Python 3.11 x64 first.' }
}
& $python -m pip --version | Out-Null
if ($LASTEXITCODE -ne 0) {
    & $python -m ensurepip
    if ($LASTEXITCODE -ne 0) { throw 'Unable to bootstrap pip.' }
}
$pipArgs = @('-m', 'pip', 'install', '-r', (Join-Path $PSScriptRoot 'requirements.txt'))
if ($Wheelhouse) { $pipArgs += @('--no-index', '--find-links', $Wheelhouse) }
& $python @pipArgs
if ($LASTEXITCODE -ne 0) { throw 'Unable to install Python dependencies.' }
Write-Host "Ready: $python"
