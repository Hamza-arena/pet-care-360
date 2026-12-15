# PetCare 360 3D Map — Phase 2 Report

## Phase status

**Complete.** Phase 2 passed SQLite and PostgreSQL verification, including the full test suite and migration upgrade/downgrade/upgrade cycle. Phase 2 is committed as described at the end of this report. Per the phase gate, Phase 3 has not started.

The project remains standalone in `D:\2\3d map` and has no dependency on `pet_care_we_dev`.

## Phase 1 gate additions completed before Phase 2 code

The original Phase 1 suite had 7 tests. Before writing Phase 2 geo code, the following missing direct coverage was added:

- login rate limiting;
- unauthenticated access to every protected admin route;
- CSRF rejection on every POST route;
- `booking_url` rejection for both `http://` and `javascript:` URLs;
- latitude/longitude range enforcement at the database CHECK-constraint level;
- database index inspection;
- deactivation retaining the row instead of deleting it.

The suite increased to 21 tests after these gate tests, and to **38 tests** after the Phase 2 API tests.

## Phase 2 implementation

- Added `app/services/places.py` with:
  - `haversine_km()`;
  - finite/range validation;
  - exact 5/10/20 km radius validation;
  - SQL bounding-box prefilter;
  - exact distance filtering and deterministic distance/id ordering;
  - limit/offset pagination and total count.
- Added `GET /api/places/nearby`.
- The API returns only active, public places with active place types.
- Type filtering uses database-backed `PlaceType.key` values.
- Invalid or missing parameters return a consistent JSON 4xx error:

  ```json
  {"error": {"code": "invalid_parameter", "message": "..."}}
  ```

- The nearby response includes `id`, `name`, `type`, `lat`, `lng`, `distance_km`, `address`, `phone`, `bookable`, `clinic_url`, and `total_count`.
- WhatsApp and external booking URLs are deliberately not included in the nearby response.
- Added a public JSON place-detail route for the returned `clinic_url`.
- Added root-safe commands: the map migration directory is resolved from the map project, and map tests add their own project root to `sys.path`.
- Added `scripts/verify_postgres.ps1` to prevent accidental cross-project test collection and to pass the PostgreSQL URL to both tests and migrations.

## SQLite verification

Commands run from `D:\2\3d map`:

```text
python -m pytest -q
38 passed in 6.70s
```

Compilation passed:

```text
python -m compileall -q app migrations run.py
PASS
```

Migration cycle passed:

```text
python -m flask --app run db upgrade
INFO  [alembic.runtime.migration] Context impl SQLiteImpl.
INFO  [alembic.runtime.migration] Will assume non-transactional DDL.
INFO  [alembic.runtime.migration] Running upgrade  -> 0001_initial_map_schema, Initial standalone map schema.

python -m flask --app run db downgrade base
INFO  [alembic.runtime.migration] Context impl SQLiteImpl.
INFO  [alembic.runtime.migration] Will assume non-transactional DDL.
INFO  [alembic.runtime.migration] Running downgrade 0001_initial_map_schema -> , Initial standalone map schema.

python -m flask --app run db upgrade
INFO  [alembic.runtime.migration] Context impl SQLiteImpl.
INFO  [alembic.runtime.migration] Will assume non-transactional DDL.
INFO  [alembic.runtime.migration] Running upgrade  -> 0001_initial_map_schema, Initial standalone map schema.
```

The suite was also run from `D:\2` with the targeted command:

```text
python -m pytest "3d map/tests" -q
38 passed in 8.87s
```

## PostgreSQL parity verification

Run by the owner on Windows against **PostgreSQL 17**, database `map_test`, using the PostgreSQL test URL. The URL and credentials are intentionally not recorded here.

Test suite:

```text
python -m pytest -q
38 passed in 10.99s
```

Migration cycle:

```text
python -m flask --app run db upgrade
INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Will assume transactional DDL.
INFO  [alembic.runtime.migration] Running upgrade  -> 0001_initial_map_schema, Initial standalone map schema.

python -m flask --app run db downgrade base
INFO  [alembic.runtime.migration] Running downgrade 0001_initial_map_schema -> , Initial standalone map schema.

python -m flask --app run db upgrade
INFO  [alembic.runtime.migration] Running upgrade  -> 0001_initial_map_schema, Initial standalone map schema.
```

### PostgreSQL constraint and index confirmation

`test_database_check_constraints_and_indexes` ran as part of the 38-test PostgreSQL suite. It verified:

- database CHECK constraint `ck_places_latitude_range`;
- database CHECK constraint `ck_places_longitude_range`;
- coordinate index `ix_places_coordinates`;
- visibility index `ix_places_visibility`;
- type index `ix_places_place_type_id`;
- active index `ix_places_is_active`;
- public index `ix_places_is_public`.

The test also issued raw invalid inserts for latitude `91` and longitude `181`, bypassing the ORM validation layer, and confirmed PostgreSQL rejected both at the database constraint level. This confirms the schema constraints and indexes behave as expected on PostgreSQL as well as SQLite.

## Phase 2 verification checklist

- [x] Haversine zero-distance result.
- [x] Haversine known value: 1 degree latitude is approximately 111.195 km.
- [x] Haversine symmetry.
- [x] Antipodal-distance sanity check.
- [x] Exactly 5.0 km is included.
- [x] 5.01 km is excluded from a 5 km search.
- [x] Only 5, 10, and 20 km radius values are accepted.
- [x] Invalid radius values return 4xx and are not silently clamped.
- [x] Missing, nonnumeric, and out-of-range latitude/longitude values return 4xx.
- [x] Results are sorted by exact distance, with id as a deterministic tie-breaker.
- [x] Pagination returns no duplicates or gaps and preserves total count.
- [x] Type filter returns only the selected active database-backed type.
- [x] Active and public visibility rules exclude inactive/private places.
- [x] Empty results return an empty result list and zero total count.
- [x] Response excludes unrequested WhatsApp and booking URL fields.
- [x] Database CHECK constraints and indexes verified on SQLite and PostgreSQL.
- [x] Full 38-test suite passes on SQLite and PostgreSQL.

The following original checklist items are intentionally deferred to their planned phases: top-three result cards, map clear behavior, browser geolocation, full detail/booking button behavior, geocoder policy, privacy logging audit, accessibility, public endpoint rate limits, EXPLAIN/performance tuning, and deployment smoke tests.

## Known issues and later decisions

- The public map UI, 2D/3D toggle experience, radius suggestions, and result cards are Phase 3/4 work.
- The current nearby API has no public rate limiter; public rate limiting belongs to Phase 6.
- The Phase 1 login limiter is process-local and is not suitable as the final multi-worker Render design. Phase 6 will move login attempts and the Phase 5 geocoder's global 1-request/second limiter to shared Redis-compatible storage. Redis is recommended because atomic counters and expirations work across workers; a database rate-limit table is the fallback.
- The public place detail route is JSON-only for now. A richer detail page and external `booking_url` button belong to a later phase.
- The nearby search currently computes exact distances in Python after the SQL bounding-box prefilter. Phase 6 will confirm the production query plan with `EXPLAIN` and add any required response caching or pagination tuning.
- No user coordinates are stored or logged by this phase.

## Commit and gate

Phase 2 will be committed with:

```text
phase 2: add nearby place geo search API
```

PostgreSQL parity is now complete. After the commit, work stops and waits for the owner's `continue` message before Phase 3.
