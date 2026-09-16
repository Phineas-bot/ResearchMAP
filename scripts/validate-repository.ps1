$ErrorActionPreference = 'Stop'

$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$RequiredPaths = @(
    'AGENTS.md',
    'README.md',
    'SECURITY.md',
    'compose.yaml',
    'docs/README.md',
    'docs/governance/source-of-truth.md',
    'docs/product/v1-scope.md',
    'docs/architecture/system-architecture.md',
    'docs/development/definitions.md',
    'docs/testing/test-strategy.md',
    'docs/adr/README.md',
    'docs/adr/template.md',
    'backend/AGENTS.md',
    'backend/app/intelligence/AGENTS.md',
    'frontend/AGENTS.md',
    'infrastructure/AGENTS.md',
    '.agents/templates/task.md',
    '.agents/templates/handoff.md',
    '.agents/templates/review.md',
    '.github/PULL_REQUEST_TEMPLATE.md'
)

$Missing = foreach ($RelativePath in $RequiredPaths) {
    if (-not (Test-Path -LiteralPath (Join-Path $RepositoryRoot $RelativePath))) {
        $RelativePath
    }
}

if ($Missing) {
    throw "Repository contract is missing required paths:`n$($Missing -join "`n")"
}

$BaselineDocuments = Get-ChildItem -LiteralPath (Join-Path $RepositoryRoot 'docs/baseline') -Filter '*.md' -File
if ($BaselineDocuments.Count -lt 11) {
    throw "Expected the baseline index plus ten revised design documents; found $($BaselineDocuments.Count)."
}

$AcceptedAdrs = Get-ChildItem -LiteralPath (Join-Path $RepositoryRoot 'docs/adr') -File | Where-Object { $_.Name -match '^\d{3}-.+\.md$' }
if ($AcceptedAdrs.Count -ne 13) {
    throw "Expected thirteen accepted architecture ADRs; found $($AcceptedAdrs.Count)."
}

foreach ($Adr in $AcceptedAdrs) {
    if (-not (Select-String -LiteralPath $Adr.FullName -Pattern '^- Status: Accepted$' -Quiet)) {
        throw "Baseline ADR is not recorded as Accepted: $($Adr.Name)"
    }
}

Push-Location $RepositoryRoot
try {
    & git diff --check HEAD
    if ($LASTEXITCODE -ne 0) {
        throw 'git diff --check reported whitespace errors.'
    }
}
finally {
    Pop-Location
}

Write-Host 'ResearchMap repository contract validation passed.'
