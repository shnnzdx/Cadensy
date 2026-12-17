[CmdletBinding()]
param(
  [string]$DatabaseName = '',
  [string]$DatabaseHost = '127.0.0.1',
  [int]$DatabasePort = 5432,
  [string]$DatabaseUser = 'postgres',
  [string]$DatabasePassword = 'postgres',
  [switch]$CanvasAcceptance,
  [switch]$ProductWideAcceptance,
  [switch]$PlannerAcceptance,
  [string]$PythonPath = ''
)

$ErrorActionPreference = 'Stop'

function Stop-ChildProcessTree([System.Diagnostics.Process]$Process) {
  if ($null -ne $Process -and -not $Process.HasExited) {
    & taskkill.exe /PID $Process.Id /T /F | Out-Null
  }
}

$runId = [guid]::NewGuid().ToString('N').Substring(0, 12)
if ([string]::IsNullOrWhiteSpace($DatabaseName)) {
  $DatabaseName = "cadensy_pr06b4_e2e_${runId}_test"
}
# Configuration precedence: explicit parameter > standard PostgreSQL env var (PG*) > safe local default.
if (-not $PSBoundParameters.ContainsKey('DatabaseHost') -and -not [string]::IsNullOrWhiteSpace($env:PGHOST)) {
  $DatabaseHost = $env:PGHOST.Trim()
}
if (-not $PSBoundParameters.ContainsKey('DatabasePort') -and -not [string]::IsNullOrWhiteSpace($env:PGPORT)) {
  $parsedPort = 0
  if (-not [int]::TryParse($env:PGPORT.Trim(), [ref]$parsedPort)) {
    throw 'Refusing database setup: PGPORT must be a valid TCP port (1-65535).'
  }
  $DatabasePort = $parsedPort
}
if (-not $PSBoundParameters.ContainsKey('DatabaseUser') -and -not [string]::IsNullOrWhiteSpace($env:PGUSER)) {
  $DatabaseUser = $env:PGUSER
}
if (-not $PSBoundParameters.ContainsKey('DatabasePassword') -and $null -ne $env:PGPASSWORD -and $env:PGPASSWORD.Length -gt 0) {
  $DatabasePassword = $env:PGPASSWORD
}
if (-not [string]::IsNullOrWhiteSpace($env:PGHOSTADDR) -and $env:PGHOSTADDR.Trim() -notin @('127.0.0.1', '::1')) {
  throw 'Refusing database setup: PGHOSTADDR must be empty or a local loopback address (127.0.0.1 or ::1).'
}
if (-not [string]::IsNullOrWhiteSpace($env:PGSERVICE) -or -not [string]::IsNullOrWhiteSpace($env:PGSERVICEFILE)) {
  throw 'Refusing database setup: PGSERVICE and PGSERVICEFILE are not allowed for the local disposable E2E runtime.'
}
if ($DatabaseHost -notin @('localhost', '127.0.0.1', '::1') -or $DatabaseName -notmatch '^cadensy_pr06b4_e2e_[a-z0-9_]+_test$') {
  throw 'Refusing database setup: host must be local and name must be an explicit cadensy_pr06b4_e2e_*_test database.'
}
if ($DatabasePort -lt 1 -or $DatabasePort -gt 65535) {
  throw 'Refusing database setup: port must be a valid TCP port (1-65535).'
}

$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$backend = Join-Path $repo 'backend'
$frontend = Join-Path $repo 'frontend'
$python = if ($PythonPath) { (Resolve-Path -LiteralPath $PythonPath).Path } else { Join-Path $backend '.venv\Scripts\python.exe' }
$temporaryRoot = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath())
$runRoot = Join-Path $temporaryRoot "cadensy-pr06b4-$runId"
New-Item -ItemType Directory -Path $runRoot -ErrorAction Stop | Out-Null
$runRoot = (Resolve-Path -LiteralPath $runRoot).Path
if (-not $runRoot.StartsWith($temporaryRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
  throw 'Refusing E2E setup outside the system temporary directory.'
}
$fixture = Join-Path $runRoot 'fixture.json'
$control = Join-Path $runRoot 'runtime-control'
$artifactRoot = if ($PlannerAcceptance) {
  Join-Path $repo 'frontend\test-results\planner-product-acceptance'
} else {
  Join-Path $repo 'frontend\test-results\canvas-browser-acceptance'
}
$artifactDirectory = Join-Path $artifactRoot $runId

$databaseCreated = $false
$backendProcess = $null
$frontendProcess = $null
$runtimeOffBackend = $null
$runtimeOffFrontend = $null

$managedEnvironmentNames = @(
  'PGPASSWORD', 'CADENSY_E2E_DATABASE_NAME', 'CADENSY_E2E_DB_HOST', 'CADENSY_E2E_DB_PORT', 'CADENSY_E2E_DB_USER',
  'DATABASE_URL',
  'APP_ENV', 'DISABLE_SCHEDULER', 'DEV_ALLOW_MEMBERSHIP_HEADER', 'MOCK_AI',
  'CADENSY_E2E_FAKE_RUNTIME', 'CADENSY_DURABLE_CONVERSATION_RUNTIME_ENABLED',
  'CADENSY_E2E_RUNTIME_CONTROL_DIR', 'CADENSY_E2E_ARTIFACT_DIR', 'CADENSY_E2E_FRONTEND_URL', 'CORS_ORIGINS',
  'CADENSY_PA04D_CONTROLLED', 'CADENSY_PA04D_PYTHON', 'CADENSY_INVITE_HMAC_KEY', 'CADENSY_B2C_HMAC_KEY', 'CADENSY_B2C_PROTECTED_BOOKING_WRITES'
)
$previousEnvironment = @{}
foreach ($name in $managedEnvironmentNames) {
  $existing = Get-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
  if ($null -ne $existing) {
    $previousEnvironment[$name] = $existing.Value
  }
}

$env:PGPASSWORD = $DatabasePassword
$env:CADENSY_E2E_DATABASE_NAME = $DatabaseName
$env:CADENSY_E2E_DB_HOST = $DatabaseHost
$env:CADENSY_E2E_DB_PORT = [string]$DatabasePort
$env:CADENSY_E2E_DB_USER = $DatabaseUser
$env:APP_ENV = 'test'
$env:DISABLE_SCHEDULER = '1'
$env:DEV_ALLOW_MEMBERSHIP_HEADER = '0'
$env:MOCK_AI = '1'
$env:CADENSY_E2E_FAKE_RUNTIME = '1'
$env:CADENSY_DURABLE_CONVERSATION_RUNTIME_ENABLED = '1'
$env:CADENSY_E2E_RUNTIME_CONTROL_DIR = $control
$env:CADENSY_E2E_ARTIFACT_DIR = $artifactDirectory
$env:CADENSY_E2E_FRONTEND_URL = 'http://localhost:4499'
$env:CORS_ORIGINS = $env:CADENSY_E2E_FRONTEND_URL
# Synthetic test-only keyring (32 zero bytes, base64url). It enables the
# current HMAC invite contract without reading a local or production secret.
$env:CADENSY_INVITE_HMAC_KEY = '{"v":1,"active_key_id":1,"keys":{"1":"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"}}'
$env:CADENSY_B2C_HMAC_KEY = 'cadensy-pr06b4-e2e-local-only'
$env:CADENSY_B2C_PROTECTED_BOOKING_WRITES = '1'

$buildDatabaseUrl = @'
import os
from sqlalchemy.engine import URL

url = URL.create(
    drivername="postgresql+psycopg",
    username=os.environ["CADENSY_E2E_DB_USER"],
    password=os.environ["PGPASSWORD"],
    host=os.environ["CADENSY_E2E_DB_HOST"],
    port=int(os.environ["CADENSY_E2E_DB_PORT"]),
    database=os.environ["CADENSY_E2E_DATABASE_NAME"],
)
print(url.render_as_string(hide_password=False), end="")
'@
$createDatabase = @'
import os
import psycopg
from psycopg import sql

name = os.environ["CADENSY_E2E_DATABASE_NAME"]
with psycopg.connect(
    host=os.environ["CADENSY_E2E_DB_HOST"],
    port=int(os.environ["CADENSY_E2E_DB_PORT"]),
    user=os.environ["CADENSY_E2E_DB_USER"],
    password=os.environ["PGPASSWORD"],
    dbname="postgres",
    autocommit=True,
    connect_timeout=5,
) as connection:
    exists = connection.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
    if exists:
        raise SystemExit("Disposable database already exists; refusing to overwrite it.")
    connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
'@
$dropDatabase = @'
import os
import psycopg
from psycopg import sql

name = os.environ["CADENSY_E2E_DATABASE_NAME"]
with psycopg.connect(
    host=os.environ["CADENSY_E2E_DB_HOST"],
    port=int(os.environ["CADENSY_E2E_DB_PORT"]),
    user=os.environ["CADENSY_E2E_DB_USER"],
    password=os.environ["PGPASSWORD"],
    dbname="postgres",
    autocommit=True,
    connect_timeout=5,
) as connection:
    connection.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
'@

try {
  if ($PlannerAcceptance) {
    foreach ($port in @(8000, 4499)) {
      $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $port)
      try { $listener.Start() } catch { throw "Refusing PA-04D: local port $port is already in use." }
      finally { $listener.Stop() }
    }
  }
  if (-not (Test-NetConnection $DatabaseHost -Port $DatabasePort -InformationLevel Quiet -WarningAction SilentlyContinue)) {
    throw "Local PostgreSQL is not reachable at $DatabaseHost`:$DatabasePort; no database was changed."
  }
  $databaseUrl = ($buildDatabaseUrl | & $python -)
  if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($databaseUrl)) {
    throw 'Disposable database URL construction failed.'
  }
  $env:DATABASE_URL = $databaseUrl
  $createDatabase | & $python -
  if ($LASTEXITCODE -ne 0) { throw 'Disposable database creation failed.' }
  $databaseCreated = $true

  if ($PlannerAcceptance) { $env:CADENSY_PA04D_CONTROLLED = '1' }
  Push-Location $backend
  try {
    & $python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw 'Alembic upgrade failed.' }
    if ($PlannerAcceptance) {
      & $python scripts/pa04d_fixture.py seed $fixture
    } else {
      & $python scripts/pr06b4_e2e_fixture.py seed $fixture
    }
    if ($LASTEXITCODE -ne 0) { throw 'E2E fixture seed failed.' }
  } finally {
    Pop-Location
  }

  Push-Location $frontend
  try {
    & npm.cmd run build:trip-preview
    if ($LASTEXITCODE -ne 0) { throw 'Trip preview build failed.' }
  } finally {
    Pop-Location
  }

  $backendProcess = if ($PlannerAcceptance) {
    Start-Process -FilePath $python -ArgumentList 'scripts/pa04d_controlled_runtime.py' -WorkingDirectory $backend -WindowStyle Hidden -PassThru
  } else { Start-Process -FilePath $python -ArgumentList '-m','uvicorn','app.api.main:app','--host','127.0.0.1','--port','8000' -WorkingDirectory $backend -WindowStyle Hidden -PassThru }
  try {
    $frontendProcess = Start-Process -FilePath 'npm.cmd' -ArgumentList 'run','dev','--','--host=localhost','--port=4499','--strictPort' -WorkingDirectory $frontend -WindowStyle Hidden -PassThru
    Push-Location $frontend
    try {
      if ($PlannerAcceptance) {
        $env:CADENSY_PA04D_PYTHON = $python
        & node tests/pa04d-product-acceptance.mjs $fixture
      } elseif ($ProductWideAcceptance) {
        & node tests/pr06b4-local-browser-e2e.mjs $fixture --product-wide
      } elseif ($CanvasAcceptance) {
        & node tests/pr06b4-local-browser-e2e.mjs $fixture --canvas-only
      } else {
        & node tests/pr06b4-local-browser-e2e.mjs $fixture
      }
      if ($LASTEXITCODE -ne 0) { throw 'Browser E2E run failed.' }
    } finally {
      Pop-Location
    }
  } finally {
    Stop-ChildProcessTree $frontendProcess
    Stop-ChildProcessTree $backendProcess
    $frontendProcess = $null
    $backendProcess = $null
  }

  if ($CanvasAcceptance -or $ProductWideAcceptance -or $PlannerAcceptance) { return }

  # Runtime-off is a distinct process so Chromium observes the actual backend
  # capability declaration rather than a client-side stub.
  $env:CADENSY_DURABLE_CONVERSATION_RUNTIME_ENABLED = '0'
  $runtimeOffBackend = Start-Process -FilePath $python -ArgumentList '-m','uvicorn','app.api.main:app','--host','127.0.0.1','--port','8000' -WorkingDirectory $backend -WindowStyle Hidden -PassThru
  try {
    $runtimeOffFrontend = Start-Process -FilePath 'npm.cmd' -ArgumentList 'run','dev','--','--host=localhost','--port=4499','--strictPort' -WorkingDirectory $frontend -WindowStyle Hidden -PassThru
    Push-Location $frontend
    try {
      & node tests/pr06b4-local-browser-e2e.mjs $fixture --runtime-off
      if ($LASTEXITCODE -ne 0) { throw 'Runtime-off browser E2E run failed.' }
    } finally {
      Pop-Location
    }
  } finally {
    Stop-ChildProcessTree $runtimeOffFrontend
    Stop-ChildProcessTree $runtimeOffBackend
    $runtimeOffFrontend = $null
    $runtimeOffBackend = $null
  }
} finally {
  Stop-ChildProcessTree $frontendProcess
  Stop-ChildProcessTree $backendProcess
  Stop-ChildProcessTree $runtimeOffFrontend
  Stop-ChildProcessTree $runtimeOffBackend

  $cleanupFailures = @()
  if ($PlannerAcceptance -and (Test-Path -LiteralPath (Join-Path $control 'pa04d-trace.jsonl'))) {
    New-Item -ItemType Directory -Path $artifactDirectory -Force | Out-Null
    Copy-Item -LiteralPath (Join-Path $control 'pa04d-trace.jsonl') -Destination (Join-Path $artifactDirectory 'runtime-trace.jsonl')
  }
  if ($databaseCreated) {
    try {
      $dropDatabase | & $python -
      if ($LASTEXITCODE -ne 0) { $cleanupFailures += 'Disposable database cleanup failed.' }
    } catch {
      $cleanupFailures += 'Disposable database cleanup failed.'
    }
  }
  try {
    if (Test-Path -LiteralPath $runRoot) {
      $resolvedCleanup = (Resolve-Path -LiteralPath $runRoot).Path
      if (-not $resolvedCleanup.StartsWith($temporaryRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'Refusing cleanup outside the system temporary directory.'
      }
      Remove-Item -LiteralPath $runRoot -Recurse -Force
    }
  } catch {
    $cleanupFailures += 'Temporary E2E directory cleanup failed.'
  }
  foreach ($name in $managedEnvironmentNames) {
    try {
      if ($previousEnvironment.ContainsKey($name)) {
        Set-Item -LiteralPath "Env:$name" -Value $previousEnvironment[$name]
      } else {
        Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
      }
    } catch {
      $cleanupFailures += "Environment restoration failed for $name."
    }
  }
  if ($cleanupFailures.Count -gt 0) {
    throw ($cleanupFailures -join ' ')
  }
}
