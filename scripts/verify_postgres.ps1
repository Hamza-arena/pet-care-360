$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($env:TEST_DATABASE_URL)) {
    throw "Set TEST_DATABASE_URL to a real throwaway PostgreSQL URL before running this script."
}
if ($env:TEST_DATABASE_URL -match "USER|PASSWORD|HOST|DBNAME|ACTUAL_") {
    throw "TEST_DATABASE_URL still contains example placeholders. Copy the real connection string from Neon/PostgreSQL and keep credentials out of chat."
}

$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $projectRoot
try {
    # The test fixture reads TEST_DATABASE_URL; Flask-Migrate reads DATABASE_URL.
    $env:DATABASE_URL = $env:TEST_DATABASE_URL

    python -m pytest -q
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    python -m flask --app run db upgrade
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    python -m flask --app run db downgrade base
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    python -m flask --app run db upgrade
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    Pop-Location
}
