[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)][int]$DatabasePort,
  [switch]$OriginalJourney,
  [switch]$ParisOnly
)
$ErrorActionPreference = 'Stop'
if (-not $env:PGPASSWORD) { throw 'Set the local disposable PostgreSQL password in PGPASSWORD.' }
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$source = Get-Content -Raw (Join-Path $repo 'backend/scripts/run_pr06b4_local_e2e.ps1')
$rootLine = '$repo = (Resolve-Path (Join-Path $PSScriptRoot ''..\..'')).Path'
if (-not $source.Contains($rootLine)) { throw 'Local runner root changed.' }
$source = $source.Replace($rootLine, ('$repo = ''' + $repo.Replace("'","''") + ''''))
$source = $source.Replace("'scripts/pa04d_controlled_runtime.py'", '(Join-Path $repo ''frontend/tests/pa05h2-stage-a-runtime.py'')')
if ($OriginalJourney) {
  $source = $source.Replace('tests/pa04d-product-acceptance.mjs', 'tests/pa05h2-product-acceptance.mjs')
  $source = $source.Replace('frontend\test-results\planner-product-acceptance', 'frontend\test-results\pa05h2-stage-a-journey')
} else {
  $source = $source.Replace('tests/pa04d-product-acceptance.mjs', 'tests/pa05h2-stage-a-scenarios.mjs')
  $source = $source.Replace('frontend\test-results\planner-product-acceptance', 'frontend\test-results\pa05h2-stage-a')
}
if ($ParisOnly) {
  $source = $source.Replace('& node tests/pa05h2-stage-a-scenarios.mjs $fixture',
    '& node tests/pa05h2-stage-a-scenarios.mjs $fixture --paris-only')
  $env:CADENSY_STAGE_A_DIAG = '1'
}
try {
  & ([scriptblock]::Create($source)) -PlannerAcceptance -DatabasePort $DatabasePort -DatabaseHost '127.0.0.1'
} finally {
  if ($ParisOnly) { Remove-Item Env:CADENSY_STAGE_A_DIAG -ErrorAction SilentlyContinue }
}
