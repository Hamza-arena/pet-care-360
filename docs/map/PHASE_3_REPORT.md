# PetCare 360 3D Map — Phase 3 Report

## Phase status

**Complete for the available environment.** Phase 3 public map UI, carry-over fixes, Python tests, and JavaScript state/XSS tests are complete. The browser smoke spec is included but was not executed because Playwright and a browser are not installed in this environment; exact install and manual fallback steps are documented below. Phase 4 has not started.

## Carry-over fixes

- Public place detail now has direct tests proving 404 for:
  - inactive places;
  - non-public places;
  - places whose type is inactive.
- Added `GET /api/place-types`, returning only active types as `{key, label}`. No private fields are returned.
- Phase 6 limiter plan: start with a database-table limiter. At this project's current scale, a table keyed by limiter name/key and window with an atomic upsert/row lock avoids adding an operational service. Move to Redis only if Render worker count, concurrent login bursts, or geocoder contention causes row-lock/latency pressure; Redis then becomes justified by atomic shared counters and expirations across workers.

## Phase 3 implementation

- Added public `/find-care` page.
- Added MapLibre GL JS map using `MAPTILER_STYLE_URL` and `MAPTILER_API_KEY` from environment-backed template configuration.
- Missing/invalid MapTiler configuration and map load errors show a visible message instead of leaving a blank map.
- 2D is the default. The optional 3D toggle changes pitch/bearing and adds building extrusion only when the configured style exposes compatible building data. Search and saving do not depend on 3D.
- Added active database-backed type chips loaded from `/api/place-types`.
- Added 5/10/20 km controls with 5 km default, use-my-location handling, click-to-drop-pin, clear, visible radius circle, user marker, type-specific place markers, fit-to-results, empty state, and attribution.
- Added URL state synchronization for `lat`, `lng`, `radius`, and `type`.
- Added abort-safe request coordination and debounce. Clear cancels the current request, invalidates stale responses, removes markers/circle/pin/results, restores 5 km, deselects type, and removes URL query parameters.
- User-derived coordinates are rounded to three decimals before URL/API use. The client does not log query strings or coordinates.
- Place names, addresses, phone values, type labels, marker labels, and popup/card content use DOM `textContent` or safe DOM attributes. No user-supplied value is assigned through `innerHTML`.
- Added browser smoke spec `tests/browser/find_care.spec.mjs`.

## Tests and results

### Python suite

The original 38 Phase 1/2 tests remain green, and four Phase 3 carry-over/UI endpoint tests were added.

```powershell
python -m pytest -q
```

Result:

```text
42 passed, 4 warnings in 10.86s
```

The warnings are SQLite's Python datetime adapter deprecation warnings; no test failed.

Compilation also passed:

```powershell
python -m compileall -q app migrations run.py
PASS
```

### JavaScript state and XSS suite

The normal Node test runner attempted worker isolation and hit the Windows sandbox's `spawn EPERM`. The same tests pass in single-process mode:

```powershell
node --test --test-isolation=none tests_js/*.test.mjs
```

Result:

```text
5 tests passed, 0 failed
```

Coverage includes type/radius changes, clear reset, URL synchronization, three-decimal privacy rounding, aborting stale requests, and rendering `<script>alert(1)</script>` as text rather than HTML.

### Browser smoke test

Playwright and a browser executable were not installed in this environment, so `npm run test:browser` was not executed. The smoke test is present at `tests/browser/find_care.spec.mjs` and covers type selection, marker appearance, and Clear removal.

Install/run when browser tooling is available:

```powershell
Set-Location "D:\2\3d map"
npm install
npx playwright install chromium
python -m flask --app run run --debug
```

In a second terminal:

```powershell
Set-Location "D:\2\3d map"
npm run test:browser
```

Manual fallback if browser installation is not possible:

1. Configure a real `MAPTILER_STYLE_URL` and restricted `MAPTILER_API_KEY`, run the migration, start Flask, and open `/find-care`.
2. Confirm the page shows a map or a clear configuration/load error; confirm 2D is selected by default and 3D is optional.
3. Confirm type chips are loaded from `/api/place-types`, click a type, click the map, and confirm nearby markers/cards appear.
4. Change 5/10/20 km and confirm the URL/radius circle/results update.
5. Deny geolocation and confirm the clear fallback message says to drop a pin; repeat with browser geolocation available.
6. Start a search, immediately press Clear, and confirm markers/results/circle/pin disappear, the URL has no query parameters, and old results do not return.
7. Use a place name `<script>alert(1)</script>` and confirm the literal text appears without script execution in cards/popups.
8. Switch to 3D and back to 2D; confirm search and results remain functional even if the style has no building layer.

### PostgreSQL re-verification commands

Phase 2 PostgreSQL parity was already completed on PostgreSQL 17. After Phase 3 changes, rerun the complete Python suite and migration cycle against the local/throwaway PostgreSQL database with:

```powershell
Set-Location "D:\2\3d map"
$env:TEST_DATABASE_URL = "postgresql://REAL_USER:REAL_PASSWORD@REAL_HOST/REAL_DB?sslmode=require"
& "D:\2\3d map\scripts\verify_postgres.ps1"
node --test --test-isolation=none tests_js/*.test.mjs
```

Use real connection values; do not paste credentials into chat. The script runs `pytest`, then `db upgrade`, `db downgrade base`, and `db upgrade` again. It copies `TEST_DATABASE_URL` to `DATABASE_URL` for Flask-Migrate.

## Verification checklist

- [x] Carry-over detail 404 rules tested for inactive, non-public, and inactive-type places.
- [x] Active-only `/api/place-types` endpoint tested with a private-data shape assertion.
- [x] Public `/find-care` route and controls present.
- [x] MapTiler style/key are environment-backed.
- [x] Missing/invalid map configuration shows a visible error.
- [x] 2D default and optional 3D pitch/bearing/building behavior implemented.
- [x] Active type chips loaded from the API.
- [x] 5/10/20 km controls and 5 km default implemented.
- [x] Use-my-location denied/unavailable/timeout fallbacks implemented.
- [x] Click-to-drop-pin implemented.
- [x] Clear removes state and cancels stale nearby requests.
- [x] URL state sync and reload restoration implemented.
- [x] User coordinates rounded to three decimals before API/URL use.
- [x] No query strings or coordinates are logged by the public map client.
- [x] Type-specific markers, distinct user pin, radius circle, fit-bounds, empty state, mobile layout, and attribution implemented.
- [x] User-supplied place text is rendered with safe DOM APIs; XSS tests pass.
- [x] Python regression suite passes: 42 tests.
- [x] JavaScript state/XSS suite passes: 5 tests.
- [ ] Browser smoke execution: blocked by missing Playwright/browser; spec and manual fallback are documented.

## Known issues and boundaries

- Browser automation still needs a one-time Playwright/browser installation or the documented manual walkthrough.
- Public API rate limiting is deferred to Phase 6. The Phase 6 design starts with a database-table limiter and will only move to Redis if multi-worker contention/latency justifies the extra service.
- Optional terrain is not enabled; Phase 3 only uses pitch/bearing and provider-dependent building extrusion.
- Public detail remains JSON-only and booking remains outside this project.

## Commit and gate

Phase 3 is ready to commit after the final checks. After the commit, work stops and waits for the owner's `continue` message before Phase 4.
