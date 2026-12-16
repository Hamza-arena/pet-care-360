# PetCare 360 3D Map — Phase 4 Report

## Phase status

Phase 4 implementation and the available local verification are complete. The standalone project remains in `D:\2\3d map` and does not import or depend on `pet_care_we_dev`.

The local SQLite suite, JavaScript suite, and Python compilation passed. PostgreSQL re-verification must be run with the owner's real local/throwaway PostgreSQL URL because no `TEST_DATABASE_URL` is configured in this environment. Playwright is also not installed here; the browser command and manual checks are included below.

## Phase 4 fix section — manual-check bugs

### Coordinate `NaN` on existing-place edit

Root cause: the existing coordinate was stored as a `[longitude, latitude]` array for MapLibre, then passed to `writeCoordinates()`, which expects an object with `.lat` and `.lng`. Both properties were therefore `undefined`, and `toFixed()` produced `NaN` in the form inputs.

The fix keeps the MapLibre center as `[lng, lat]` but keeps the parsed existing location as `{lat, lng}` when calling the marker/input code. A shared `place_picker_state.js` parser now accepts normal and padded decimal values such as `31.19060`, accepts a single decimal comma, rejects empty/out-of-range/non-numeric values, and returns `null` without writing anything for invalid or incomplete input. The server-side edit test confirms stored values render in both coordinate inputs and map data attributes.

### Visible CSRF token in the Actions column

The deactivate form used `{{ csrf_token() }}` as raw text. It now uses `<input type="hidden" name="csrf_token" value="...">`, matching the sign-out form and Flask-WTF `hidden_tag()` forms for login, place, and place-type forms. The regression test checks every admin form page and confirms each token is inside a hidden input and absent from visible HTML text. The Actions CSS also resets form margins so the Deactivate action remains aligned with Edit.

## Carry-over fixes

- `scripts/verify_postgres.ps1` now rejects only the literal examples `REAL_USER`, `REAL_PASSWORD`, `REAL_HOST`, `REAL_DB`, and `ACTUAL_*`. A real local URL such as `postgresql://postgres:<password>@localhost:5432/map_test` is accepted.
- PostgreSQL tests and migrations now use two databases. The Python suite uses `TEST_DATABASE_URL`; the script freshly recreates `<test_database>_migrations` for `upgrade`, `downgrade base`, and `upgrade`, then drops that temporary database. This avoids stale `alembic_version` state left by running the test fixture and migration cycle on the same database.
- The two-database setup and PostgreSQL permissions are documented in `README.md`.
- The default map center is Pakistan (`longitude 69.3451`, `latitude 30.3753`, approximately zoom 5.2) on `/find-care` and the admin place form. Existing admin coordinates load at approximately zoom 14; changing valid latitude and longitude inputs moves the pin and map.
- Admin navigation now includes **Place types**. The place form has a visible **Create new place type** link, and saving a new type returns to the place form. Place type labels can be edited without changing their stable keys.
- Invalid/stale CSRF POSTs now redirect with **This page expired, please try again**. A freshly rendered admin sign-out form includes a CSRF token and signs out successfully.
- Radius buttons have a visible selected state and `aria-pressed` state on click and after URL restoration. Public cards and map popups use `type_label` (for example, `Horse Care`) rather than the raw key.

## Phase 4 implementation

- Added a results panel with the nearest three highlighted cards (`HIGHLIGHT_COUNT=3`) and a **Show more** action for additional returned results.
- Card hover/focus and marker hover highlight the corresponding map marker/card relationship. Card and popup activation opens the HTML place detail page.
- Added HTML `GET /places/<id>` detail pages with escaped name, type label, address, opening hours, and distance when the rounded search origin is present.
- Added Call, WhatsApp, and Directions actions. A **Book appointment** action appears only for a valid HTTPS `booking_url` and opens in a new tab with `noopener`.
- Inactive, private, and inactive-type places continue to return 404 from public detail.
- Fewer than three results suggest the next allowed radius (`5 -> 10 -> 20`); a 20 km empty search gives a clear no-results message without suggesting another radius.
- Search scheduling now cancels any in-flight request when location, type, or radius changes. Clear also cancels requests and resets markers, circle, pin, results, filters, radius, and URL state.
- User text remains rendered through escaped Jinja output or DOM `textContent`; no user-supplied value is assigned through `innerHTML`.

## Verification results

### SQLite Python suite

```powershell
Set-Location "D:\2\3d map"
python -m pytest -q
```

Result:

```text
49 passed, 4 warnings in 12.68s
```

The warnings are SQLite's Python datetime adapter deprecation warnings. No test failed.

### JavaScript state/XSS suite

```powershell
node --test --test-isolation=none tests_js/*.test.mjs
```

Result:

```text
9 tests passed, 0 failed
```

Coverage includes radius active state on click and URL restore, type/radius changes, Clear reset, URL coordinate rounding, stale-request cancellation primitives, top-three visibility/next-radius logic, type-label card rendering, and XSS-safe place names.

### Python compilation and static safety checks

```powershell
python -m compileall -q app migrations run.py
git diff --check
```

Both passed. The public map JavaScript contains no `innerHTML` assignment or coordinate/query logging.

### Browser smoke test

The smoke spec is `tests/browser/find_care.spec.mjs`, with the default base URL configured in `playwright.config.mjs`. It was not executed in this environment because `node_modules/@playwright/test` and a browser executable are not installed.

When browser tooling is available:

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

The spec checks active radius state, URL restore, type-label card text, marker appearance, and Clear removal. It also includes an admin edit regression test. That test is skipped unless the existing-place environment variables are supplied:

```powershell
$env:MAP_ADMIN_USERNAME = "admin"
$env:MAP_ADMIN_PASSWORD = "your-local-admin-password"
$env:MAP_EXISTING_PLACE_ID = "4"
$env:MAP_EXPECTED_LAT = "31.1906"
$env:MAP_EXPECTED_LNG = "74.4604"
npm run test:browser
```

For a real MapTiler map, configure a restricted development `MAPTILER_API_KEY` and `MAPTILER_STYLE_URL` first.

## PostgreSQL re-verification commands

Run these from PowerShell with real credentials kept local. Do not paste the connection string into chat:

```powershell
Set-Location "D:\2\3d map"
$env:TEST_DATABASE_URL = "postgresql://postgres:REAL_PASSWORD@localhost:5432/map_test"
$env:MIGRATION_DATABASE_NAME = "map_test_migrations"
& "D:\2\3d map\scripts\verify_postgres.ps1"
node --test --test-isolation=none tests_js/*.test.mjs
python -m compileall -q app migrations run.py
```

The script runs `pytest` against `map_test`, creates a fresh `map_test_migrations`, runs migration upgrade/downgrade/upgrade there, and removes the migration database. The PostgreSQL role needs permission to create/drop databases and terminate connections to the temporary migration database. The PostgreSQL suite includes the coordinate CHECK-constraint and coordinate/visibility/type/active/public index assertions from Phase 2.

## Verification checklist

- [x] Separate PostgreSQL test and migration databases implemented and documented.
- [x] Local PostgreSQL URL placeholder check accepts `postgres`, `localhost`, and ordinary passwords.
- [x] Pakistan default map view implemented on public and admin maps.
- [x] Admin coordinate input/existing-place map synchronization implemented.
- [x] Create-place-type link, return flow, Place types navigation, and label editing implemented.
- [x] Friendly stale-CSRF response implemented and fresh sign-out tested.
- [x] Radius active state tested on click and URL restoration.
- [x] Type labels shown on cards/popups and covered by tests.
- [x] Three highlighted result cards and Show more implemented.
- [x] Marker/card synchronization implemented.
- [x] HTML detail page, escaped fields, distance, opening hours, and actions implemented.
- [x] Conditional HTTPS booking action implemented with new-tab behavior.
- [x] Radius suggestions and 20 km no-results message implemented.
- [x] Public detail 404 rules retained and tested.
- [x] SQLite Python regression: 49 passed.
- [x] JavaScript regression: 9 passed, including coordinate parsing/sync cases.
- [x] CSRF hidden-input regression covers login, sign-out, place, place-type, and deactivate forms.
- [x] Python compilation and diff checks passed.
- [ ] PostgreSQL Phase 4 rerun: requires the owner's configured PostgreSQL URL.
- [ ] Playwright execution: requires installing Playwright and Chromium, or completing the manual browser walkthrough.

## Known issues and boundaries

- PostgreSQL and browser commands are ready but were not executable in this environment without the owner's database URL and a browser installation. Phase 2 PostgreSQL parity and the owner's Phase 3 PostgreSQL/browser approvals remain recorded in the earlier reports.
- The migration recreation helper assumes a PostgreSQL server where the configured role can create/drop databases. A managed provider that forbids those operations needs two provider-supported databases or a provider-specific branch workflow.
- Terrain remains optional and is not required by any 2D or search behavior. Public rate limiting and the shared database-table limiter plan remain Phase 6 work.

## Commit and gate

This Phase 4 fix set is committed after the available verification. Work stops here and waits for the owner's review/`continue`; Phase 5 has not started.
