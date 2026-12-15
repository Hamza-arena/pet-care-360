# PetCare 360 3D Map — Phase 2 Status Report

> Superseded by [PHASE_2_REPORT.md](PHASE_2_REPORT.md). PostgreSQL parity is complete and Phase 2 is now closed.

## Status

**Blocked at database-parity gate.** Phase 2 implementation and SQLite verification are complete. The final `PHASE_2_REPORT.md`, Phase 2 commit, and phase approval are intentionally pending until the same checks pass against PostgreSQL.

## Completed before Phase 2 code

The following Phase 1 checklist items were not directly covered by the original seven tests and were added before Phase 2 implementation:

- login rate limiting;
- unauthenticated access to every protected admin route;
- CSRF rejection on every POST route;
- `booking_url` rejection for both `http://` and `javascript:` values;
- latitude/longitude range enforcement at the database CHECK-constraint level;
- database index inspection;
- deactivation retaining the row instead of deleting it.

The test count increased from 7 to 21 after these gate tests, then to **38 tests** after the Phase 2 API tests were added.

## Phase 2 implementation

- Added `haversine_km()` with finite/range validation and known-distance coverage.
- Added SQL bounding-box prefilter followed by exact Haversine filtering and distance ordering.
- Added `GET /api/places/nearby`.
- Accepted radii are exactly `5`, `10`, and `20` km. Other values return a structured 4xx response; values are not silently clamped.
- Added type filtering through active database-backed `PlaceType` rows.
- Only active, public places with active place types are returned.
- Added limit/offset pagination and `total_count`.
- Added response fields required for discovery: id, name, type, lat, lng, distance, address, phone, bookable, clinic URL.
- Kept WhatsApp and external booking URL out of the nearby response.
- Added a public JSON place-detail endpoint for the returned `clinic_url`.

## SQLite verification

Run from `D:\2\3d map`:

```text
python -m pytest -q
38 passed
```

Also passed:

```text
python -m compileall -q app migrations run.py
python -m flask --app run db upgrade
python -m flask --app run db downgrade base
python -m flask --app run db upgrade
```

SQLite tests cover Haversine symmetry/known values, exact 5.0 km inclusion, 5.01 km exclusion, ordering, pagination, type filtering, active/public visibility, empty results, invalid/missing parameters, structured 4xx errors, no unrequested private fields, and 1,000 test fixtures.

The project also supports running from the workspace root, which contains the separate clinic web project:

```powershell
python -m flask --app "3d map/run.py" db upgrade
python -m pytest "3d map/tests" -q
```

The Flask migration directory is now resolved from the map project itself, and the map test `conftest.py` adds its own project root to `sys.path`. Do not run an unscoped `python -m pytest` from `D:\2`; that intentionally collects both unrelated projects. Use the targeted command above or change directory into `D:\2\3d map` first.

## PostgreSQL verification blocker

PostgreSQL could not be started in the current environment because none of the following is available:

- Docker/Docker Compose;
- PostgreSQL server or `psql` binaries;
- `TEST_DATABASE_URL`;
- a throwaway Neon/PostgreSQL connection.

The test harness already supports PostgreSQL through `TEST_DATABASE_URL` and converts a `postgresql://` value to the installed `psycopg` driver. Once a throwaway PostgreSQL URL is available, run:

```powershell
$env:TEST_DATABASE_URL="postgresql+psycopg://user:password@host/database"
& "D:\2\3d map\scripts\verify_postgres.ps1"
```

The script copies `TEST_DATABASE_URL` to `DATABASE_URL` for Flask-Migrate, because the test fixture and the application migration CLI intentionally use separate environment variable names.

The PostgreSQL run must also confirm the two coordinate CHECK constraints and the coordinate, visibility, type, active, and public indexes through the existing inspection test.

## Later shared-limiter decision

The current Phase 1 login limiter is intentionally process-local and is not the final multi-worker design. For Phase 6, use shared Redis-compatible storage (for example, a managed Redis service) for both login attempts and the Phase 5 geocoder's global 1-request/second limiter. Redis is recommended because atomic counters/expirations work across Render workers; a database rate-limit table is the fallback if Redis is unavailable. No user coordinates should be stored in either limiter.

## Gate decision

Phase 2 cannot be marked complete yet. No final phase report or Phase 2 commit has been created. Provide a throwaway PostgreSQL connection or authorize a local PostgreSQL installation, then rerun the parity commands and finish the gate.
