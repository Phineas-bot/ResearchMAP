$ErrorActionPreference = 'Stop'

$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Python = Get-Command python -ErrorAction SilentlyContinue
if (-not $Python) {
    $Python = Get-Command python3 -ErrorAction SilentlyContinue
}
if (-not $Python) {
    throw 'Python 3.11 or later is required to validate the ResearchMAP repository contract.'
}

& $Python.Source (Join-Path $RepositoryRoot 'tools/researchmap.py') validate --target repository
if ($LASTEXITCODE -ne 0) {
    throw 'ResearchMAP repository contract validation failed.'
}
