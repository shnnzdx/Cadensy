param([Parameter(Mandatory = $true)][int]$DatabasePort)
$ErrorActionPreference = 'Stop'
if ($env:PA05H2_MODE -notin @('offline', 'live')) { throw 'Use the Stage B entry point.' }
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$source = Get-Content -Raw (Join-Path $repo 'backend/scripts/run_pr06b4_local_e2e.ps1')
$rootLine = '$repo = (Resolve-Path (Join-Path $PSScriptRoot ''..\..'')).Path'
if (-not $source.Contains($rootLine)) { throw 'Local runner root changed.' }
$source = $source.Replace($rootLine, ('$repo = ''' + $repo.Replace("'","''") + ''''))
$runtime = (Join-Path $repo 'frontend/tests/pa05h2-stage-b-runtime.py').Replace("'","''")
$source = $source.Replace("'scripts/pa04d_controlled_runtime.py'", ("'" + $runtime + "'"))
$source = $source.Replace('tests/pa04d-product-acceptance.mjs', 'tests/pa05h2-stage-b-scenarios.mjs')
$source = $source.Replace('frontend\test-results\planner-product-acceptance', 'backend\evals\reports\pa05h2_stage_b')
# Use the checked-in embedded assets. Rebuilding changes their timestamp and would
# invalidate the frozen source check before the worker starts.
$source = $source.Replace('& npm.cmd run build:trip-preview', '& $python -c "pass"')
$start = '$backendProcess = if ($PlannerAcceptance) {'
if (-not $source.Contains($start)) { throw 'Local runner startup changed.' }
$consume = @'
  if ($env:PA05H2_MODE -eq 'live') {
    & $python (Join-Path $repo 'backend/evals/pa05h2_stage_b_entry.py') --consume-marker $env:PA05H2_AUTHORIZED_SHA256 --database-port $DatabasePort
    if ($LASTEXITCODE -ne 0) { throw 'Stage B authorization marker was not consumed.' }
  }
'@
$source = $source.Replace($start, ($consume + [Environment]::NewLine + $start))
& ([scriptblock]::Create($source)) -PlannerAcceptance -DatabasePort $DatabasePort -DatabaseHost '127.0.0.1'
