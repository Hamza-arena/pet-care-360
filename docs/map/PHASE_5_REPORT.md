# PetCare 360 3D Map — Phase 5 Report

## Phase status

Phase 5 implementation and local verification are complete for the available environment. Phase 6 has not started. The project remains standalone in `D:\2\3d map`.

The SQLite suite, JavaScript suite, compilation checks, and isolated SQLite migration cycle passed. Full PostgreSQL pytest/migration re-verification requires the owner's real `TEST_DATABASE_URL`; it is not configured in this environment and is therefore listed as pending rather than claimed.

## Small fixes completed first

### Static asset cache-busting

All application CSS/JS links rendered by the templates now include `?v={{ STATIC_ASSET_VERSION }}`. The deploy-facing version is configured by `STATIC_ASSET_VERSION`; changing it forces browsers to fetch the current assets. The rendered public and admin page tests assert the versioned CSS and JS URLs.

### MapLibre missing-image warning

Added a shared MapLibre helper for both the public map and admin picker. It handles `styleimagemissing` and registers a transparent 1x1 image for the missing image id, including the blank-id case that produced `Image " " could not be loaded`. The JavaScript test confirms the placeholder is transparent, 1x1, and added only once per id.

## Phase 5 implementation

- Added submit-only **Search an area in Pakistan** UI. There is no search-as-you-type listener.
- Added `GET /api/geocode` as a server-side proxy. The browser never calls Nominatim directly.
- Added a provider adapter interface through the configured provider object/name. Nominatim is the default and sends `countrycodes=pk`, a configured timeout, and `GEOCODER_USER_AGENT` with a contact email.
- Added normalized query handling: control characters become spaces, whitespace is collapsed, queries are case-folded for cache keys, and the configurable 120-character limit returns a safe 4xx response.
- Added `geocoder_cache` with normalized query key, JSON result payload, expiry time, and TTL refresh. Cache hits return without calling the provider or consuming the limiter.
- Added `rate_limit_buckets` with a shared database limiter. The `geocoder` key allows one provider request per one-second window across workers/concurrent callers using an atomic insert and database row lock; SQLite uses a writer transaction for equivalent serialization.
- Added safe failure behavior: throttling returns 429 with a friendly retry message; provider timeout/error returns 502 with a pin-drop fallback; empty results return 200 with an empty list.
- Added short multiple-match pick list. Selecting a match moves the map, places a distinct search pin, and runs nearby search at the current radius. Clear cancels geocoder and nearby requests, removes the search pin, and clears the search box/results.
- Geocoder cache and limiter records contain no user identity or user-origin coordinates.

## Verification results

### SQLite Python suite

```powershell
Set-Location "D:\2\3d map"
python -m pytest -q
```

Result:

```text
58 passed, 4 warnings in 25.66s
```

The warnings are the existing SQLite Python datetime adapter deprecation warnings. No test failed.

The new tests cover versioned assets, normalized/cache-hit behavior, cache TTL expiry, empty results, timeout/provider errors, input sanitization, Nominatim request parameters/User-Agent, and concurrent global limiting.

### JavaScript suite

```powershell
node --test --test-isolation=none tests_js/*.test.mjs
```

Result:

```text
10 tests passed, 0 failed
```

Coverage includes Clear resetting area-search state and the MapLibre transparent placeholder helper. The browser smoke spec also mocks `/api/geocode`, selects an area, verifies the search pin, and verifies Clear empties the search box.

### Compilation and migration cycle

```powershell
python -m compileall -q app migrations run.py
node --check app/static/js/find_care.js
node --check app/static/js/maplibre_helpers.js
git diff --check
```

All passed.

An isolated SQLite migration database completed:

```powershell
$env:DATABASE_URL = "sqlite:///phase5_migration.sqlite"
python -m flask --app run db upgrade
python -m flask --app run db downgrade base
python -m flask --app run db upgrade
```

The cycle passed through `0001_initial_map_schema` and `0002_geocoder_tables` on upgrade, downgraded both revisions to base, and upgraded both revisions again.

### PostgreSQL re-verification commands

Run the following with a real throwaway/local PostgreSQL URL. Keep credentials out of chat. The script uses the test database for pytest and freshly recreates a separate migration database so the test fixture cannot leave stale Alembic state:

```powershell
Set-Location "D:\2\3d map"
$env:TEST_DATABASE_URL = "postgresql://postgres:REAL_PASSWORD@localhost:5432/map_test"
$env:MIGRATION_DATABASE_NAME = "map_test_migrations"
& "D:\2\3d map\scripts\verify_postgres.ps1"
node --test --test-isolation=none tests_js/*.test.mjs
python -m compileall -q app migrations run.py
```

Expected Python result after this Phase 5 change is `58 passed`; the migration script runs `upgrade`, `downgrade base`, and `upgrade` against the fresh migration database and then removes it. The PostgreSQL role needs permission to create/drop that temporary database and terminate connections to it.

### Browser test commands

```powershell
Set-Location "D:\2\3d map"
npm install
npx playwright install chromium
python -m flask --app run db upgrade
python -m flask --app run run --debug
```

In a second terminal:

```powershell
Set-Location "D:\2\3d map"
npm run test:browser
```

The default base URL is `http://127.0.0.1:5000`; set `$env:BASE_URL` to override it. The public smoke test mocks the geocoder. The admin edit smoke test is enabled with:

```powershell
$env:MAP_ADMIN_USERNAME = "admin"
$env:MAP_ADMIN_PASSWORD = "your-local-admin-password"
$env:MAP_EXISTING_PLACE_ID = "4"
$env:MAP_EXPECTED_LAT = "31.1906"
$env:MAP_EXPECTED_LNG = "74.4604"
npm run test:browser
```

## Verification checklist

- [x] CSS/JS template asset URLs include configurable cache-busting version.
- [x] MapLibre `styleimagemissing` warning is handled with transparent 1x1 fallback.
- [x] Submit-only Pakistan area search UI implemented.
- [x] Browser calls the server proxy, not the geocoder provider.
- [x] Swappable provider configuration and Nominatim `countrycodes=pk` adapter implemented.
- [x] Contact User-Agent, provider URL, timeout, cache TTL, rate window, and query length documented/configured.
- [x] Shared database-table limiter enforces one global request per second.
- [x] Cache hits avoid provider and limiter; TTL expiry refreshes the provider result.
- [x] Empty, timeout, provider-error, throttled, and invalid-input handling avoids 500 responses.
- [x] Query normalization strips controls and does not store user identity/origin coordinates.
- [x] Multiple matches render a safe pick list.
- [x] Selected area moves the map, adds search pin, and runs nearby search at current radius.
- [x] Clear cancels requests and clears search input, search pin, results, and state.
- [x] SQLite Python regression: 58 passed.
- [x] JavaScript regression: 10 passed.
- [x] Compilation, static checks, and SQLite migration cycle passed.
- [ ] PostgreSQL Phase 5 pytest/migration verification: requires configured owner URL.
- [ ] Playwright execution: requires installing dependencies/browser and running the documented command.

## Known issues and boundaries

- PostgreSQL Phase 5 verification and Playwright execution are pending environment/owner setup; no real geocoder request was made by the test suite.
- The default provider is Nominatim, but production must use a User-Agent with a real application identifier and contact email and must respect the provider's current usage policy.
- Cache TTL is configurable and expired rows are refreshed on the next matching request; a separate cleanup job is not needed for correctness and can be added in a later operational phase.

## Commit and gate

After the final local checks, this Phase 5 change will be committed and work will stop for the owner's PostgreSQL/browser verification and `continue`. Phase 6 has not started.
