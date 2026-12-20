[CmdletBinding()]
param([Parameter(Mandatory = $true)][int]$DatabasePort)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$source = Get-Content -Raw (Join-Path $repo 'backend/scripts/run_pr06b4_local_e2e.ps1')
$rootLine = '$repo = (Resolve-Path (Join-Path $PSScriptRoot ''..\..'')).Path'
if (-not $source.Contains($rootLine)) { throw 'Local runner root changed.' }
foreach ($required in @('scripts/pa04d_controlled_runtime.py', 'tests/pa04d-product-acceptance.mjs')) {
  if (-not $source.Contains($required)) { throw 'Local runner entry point changed.' }
}
$source = $source.Replace($rootLine, ('$repo = ''' + $repo.Replace("'", "''") + ''''))
$source = $source.Replace("'scripts/pa04d_controlled_runtime.py'", '(Join-Path $repo ''frontend/tests/pa05h2-controlled-runtime.py'')')
$source = $source.Replace('tests/pa04d-product-acceptance.mjs', 'tests/pa05h2-product-acceptance.mjs')
$source = $source.Replace('frontend\test-results\planner-product-acceptance', 'frontend\test-results\pa05h2-product-acceptance')
& ([scriptblock]::Create($source)) -PlannerAcceptance -DatabasePort $DatabasePort -DatabaseHost '127.0.0.1' -DatabasePassword 'local-only'
