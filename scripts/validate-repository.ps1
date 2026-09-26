$ErrorActionPreference = 'Stop'

$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Python = Get-Command python -ErrorAction SilentlyContinue
if (-not $Python) {
    $Python = Get-Command python3 -ErrorAction SilentlyContinue
}
if (-not $Python) {
    throw 'Python 3.11 or later is required to validate this repository.'
}

& $Python.Source (Join-Path $RepositoryRoot 'tools/harness.py') validate --target repository
if ($LASTEXITCODE -ne 0) {
    throw 'Repository validation failed.'
}
