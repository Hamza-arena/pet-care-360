$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($env:TEST_DATABASE_URL)) {
    throw "Set TEST_DATABASE_URL to a real throwaway PostgreSQL URL before running this script."
}
foreach ($placeholder in @("REAL_USER", "REAL_PASSWORD", "REAL_HOST", "REAL_DB")) {
    if ($env:TEST_DATABASE_URL.Contains($placeholder)) {
        throw "TEST_DATABASE_URL still contains the literal example value $placeholder. Copy the real connection string from Neon/PostgreSQL and keep credentials out of chat."
    }
}
if ($env:TEST_DATABASE_URL -match "ACTUAL_[A-Za-z0-9_]+") {
    throw "TEST_DATABASE_URL still contains an ACTUAL_* example value. Copy the real connection string from Neon/PostgreSQL and keep credentials out of chat."
}

$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $projectRoot
try {
    # The test fixture reads TEST_DATABASE_URL; Flask-Migrate reads DATABASE_URL.
    $env:DATABASE_URL = $env:TEST_DATABASE_URL

    python -m pytest -q
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    $migrationUrl = (python scripts/recreate_migration_db.py recreate | Select-Object -Last 1).Trim()
    if ([string]::IsNullOrWhiteSpace($migrationUrl)) { throw "Could not create the separate migration database." }
    $env:MIGRATION_DATABASE_URL = $migrationUrl
    $env:DATABASE_URL = $migrationUrl

    python -m flask --app run db upgrade
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    python -m flask --app run db check
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    python -m flask --app run db downgrade base
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    python -m flask --app run db upgrade
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    python -m flask --app run db check
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    if (-not [string]::IsNullOrWhiteSpace($migrationUrl)) {
        python scripts/recreate_migration_db.py drop
    }
    Pop-Location
}
