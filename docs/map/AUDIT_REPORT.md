# PetCare 360 Map — Phases 1–5 Full Verification Audit

Audit date: 2026-12-16 (Asia/Karachi)

## Scope and method

This was a read-only audit of `D:\2\3d map`. No source file, dependency, development database, external provider, or browser installation was changed. Temporary SQLite databases were used and removed. No real MapTiler or Nominatim request was made. The only file created by this audit is this report.

## Overall result

**PASS WITH ISSUES.** The implemented Phase 1–5 behavior passes the available SQLite and JavaScript tests and the mocked end-to-end checks. The Alembic model/migration comparison fails on two unique-index definitions, PostgreSQL and browser execution were not available, and production configuration has an unsafe fallback secret that must not be used for deployment.

## A. Repository state

### Check 1 — Repository state: PASS

- Branch: `master`.
- Commits, newest first: `59cc31d phase 5: add area search geocoder proxy`; `30d35f4 phase 4 fix: repair place coordinates and csrf forms`; `abed4eb phase 4: add results panel and place details`; `7c70ab1 phase 3: add public nearby care map UI`; `00ac2df phase 2: add nearby place geo search API`; `cb944bd phase 1: add map foundation and place registration`.
- `git status --short` was clean before the audit and remains clean apart from this newly-created audit report.
- `.env` and `map_dev.db` are ignored; `.env.example` is tracked. Temporary pytest-cache directories produced permission warnings when listing ignored files, but no tracked changes were present. The development database was not opened or modified.

### Check 2 — Alembic head, autogenerate check, and migration cycle: FAIL

- `python -m flask --app run db heads` reported exactly one head: `0002_geocoder_tables (head)`.
- On a temporary SQLite database, `db upgrade` succeeded through revisions `0001_initial_map_schema` and `0002_geocoder_tables`.
- `db downgrade base` succeeded through both revisions, and a second `db upgrade` succeeded.
- `python -m flask --app run db check` failed with these detected differences:
  - `ix_admin_users_username`: model metadata says unique, migration creates `unique=False`.
  - `ix_place_types_key`: model metadata says unique, migration creates `unique=False`.
- Evidence: `app/models.py:24,42`; `migrations/versions/0001_initial_map_schema.py:29,43`; isolated temporary migration output. This is a migration-drift finding even though the upgrade/downgrade/upgrade cycle itself passes.

### Check 3 — Runtime versions, dependency health, and pinning: PASS WITH RISK

- Python `3.14.7`; Node `v24.19.0`; npm `11.17.0`.
- `pip check`: `No broken requirements found.`
- `requirements.txt` uses compatible ranges such as `Flask>=3.1,<4` and is not fully lock-pinned. Reproducible deployment would benefit from a tested lock/constraints file.

## B. Automated verification

### Check 4 — SQLite Python suite: PASS

Command: `python -m pytest -q`

Result: `58 passed, 4 warnings in 16.42s`. The warnings were existing SQLite Python datetime-adapter deprecation warnings; no test failed or was skipped.

### Check 5 — JavaScript suite: PASS

Command: `node --test --test-isolation=none tests_js/*.test.mjs`

Result: `10 tests passed, 0 failed`.

### Check 6 — Compilation, JavaScript syntax, and diff checks: PASS

- `python -m compileall -q app migrations run.py`: passed.
- `node --check` passed for every JavaScript file under `app/static/js`.
- `git diff --check`: passed.

### Check 7 — PostgreSQL suite and migration cycle: SKIPPED

`TEST_DATABASE_URL` was not configured in this audit environment, so no PostgreSQL connection was attempted. The prior owner-run Phase 5 PostgreSQL result is not re-counted as a current audit execution. The documented command is in `docs/map/PHASE_5_REPORT.md:88-95`; it uses a test database plus a separately recreated migration database.

### Check 8 — Coverage and route-to-test mapping: SKIPPED for coverage; mapping completed

`pytest-cov` is not installed (`Package(s) not found: pytest-cov`), so no coverage percentage is claimed. The route inventory was collected with `flask routes`; route coverage mapping is below. The built-in static-file route has no direct application test, only rendered asset URL assertions.

| Route | Test evidence |
|---|---|
| `healthz` | `tests/test_phase1.py::test_health_endpoint_and_empty_state` |
| `auth.login` | `tests/test_phase1.py` login/limiter tests; `tests/test_phase1_gates.py` CSRF/auth tests |
| `auth.logout` | `tests/test_phase4.py::test_fresh_signout_works_and_stale_csrf_is_friendly` |
| `admin.places` | `tests/test_phase1.py`; `tests/test_phase1_gates.py` |
| `admin.new_place` | `tests/test_phase1.py`; `tests/test_phase1_gates.py` |
| `admin.edit_place` | `tests/test_phase1.py`; `tests/test_phase4.py` coordinate rendering |
| `admin.deactivate_place` | `tests/test_phase1.py`; `tests/test_phase1_gates.py` |
| `admin.place_types` | `tests/test_phase4.py::test_admin_place_type_navigation_create_link_and_label_edit` |
| `admin.new_place_type` | `tests/test_phase4.py::test_create_place_type_returns_to_place_form` |
| `admin.edit_place_type` | `tests/test_phase4.py::test_admin_place_type_navigation_create_link_and_label_edit` |
| `api.place_types` | `tests/test_phase3_carry.py`; `tests/test_phase4.py` |
| `api.geocode` | `tests/test_phase5.py` mocked-provider tests |
| `api.nearby_places` | `tests/test_phase2_geo.py` |
| `public.find_care` | `tests/test_phase3_carry.py`; `tests/test_phase5.py` |
| `public.place_detail` | `tests/test_phase3_carry.py`; `tests/test_phase4.py` |
| built-in `static` | No direct static-file HTTP test; asset URL/version assertions cover template links |

## C. Temporary end-to-end test-client scenario

The required five-place dataset was created in a temporary SQLite database using the exact names, coordinates, types, XSS name, and HTTPS booking URL from the audit request. An independent Haversine calculation was used for the expected distances.

### Check 9 — Nearby radius, ordering, and distance accuracy: PASS

From Paws Care at `31.13074,74.46039`: radius 5 returned 4 IDs `[1, 4, 2, 3]` and excluded All Animal Clinic; radius 10 returned 5; radius 20 returned 5. Results were distance ordered. Independent distances were approximately Paws `0.000 km`, XSS `1.03 km`, Happy Pets `1.854 km`, Dogs `2.29 km`, and All Animal `6.656 km`; API values were within the required `0.1 km`.

### Check 10 — Empty Lahore-area result: PASS

From approximately `31.52,74.35` at radius 20, the response was `{"results": [], "total_count": 0}`.

### Check 11 — Invalid parameters: PASS

Radius 7, missing radius, latitude 120, longitude 200, and non-numeric input returned structured 4xx responses; none returned 500 or silently clamped values. `app/services/places.py:50` enforces the 5/10/20 allowlist and coordinate validation.

### Check 12 — Type and visibility rules: PASS

Type filtering returned only the requested type. Nearby results exclude inactive, private, and inactive-type places; `/api/place-types` exposes active types only. `tests/test_phase3_carry.py::test_place_detail_404_for_inactive_private_and_inactive_type` verifies all three detail 404 cases. The temporary harness initially observed a stale SQLAlchemy relationship after changing a type in the same session; after `db.session.remove()`, the detail route returned 404 as expected. This was harness session state, not an application-test failure.

### Check 13 — Pagination and private-field exclusion: PASS

Limit/offset checks produced no duplicates or gaps and preserved the correct total count. Nearby responses did not contain `whatsapp` or `booking_url`. Evidence: `tests/test_phase2_geo.py::test_nearby_orders_by_distance_and_supports_pagination` and `::test_empty_result_and_response_has_no_unrequested_private_fields`.

### Check 14 — HTML place detail, labels, actions, booking and XSS: PASS

The temporary scenario returned 200 for the XSS-name and HTTPS-booking records. The XSS text was escaped; the type label was displayed; Call, WhatsApp, and Directions were present. The HTTPS record showed Book appointment; other records did not. Existing tests also reject `http://` and `javascript:` booking URLs and verify no booking button for non-bookable places.

### Check 15 — Public map HTML and asset privacy: PASS

`/find-care` rendered versioned asset URLs and the area-search box. Template/user data was not injected as unescaped inline script data. `tests/test_phase5.py::test_static_asset_urls_include_the_configured_version` covers the asset assertion.

### Check 16 — Mocked geocoder behavior: PASS

Mocked-provider checks passed for normal result, normalized cache hit without a second provider call, expired-cache refresh, empty result, timeout/provider error with 502 and pin-drop fallback, one-request-per-second throttling across different queries, control-character/length handling, Pakistan restriction, contact User-Agent, and absence of user identity/origin-coordinate fields in `geocoder_cache` and `rate_limit_buckets`. Evidence: all geocoder tests in `tests/test_phase5.py`; no real network was used.

### Check 17 — Admin security and workflow scenario: PASS

The test suite covers unauthenticated access to every protected admin route, missing/invalid CSRF on every POST, login rate limiting, stored coordinate rendering without `NaN`, place-type label creation/editing and API exposure, deactivation without deletion, invalid coordinates and non-HTTPS booking rejection, and hidden-only CSRF tokens. Evidence: `tests/test_phase1_gates.py`, `tests/test_phase1.py`, and `tests/test_phase4.py`.

## D. Static code and design audit

### Check 18 — Committed-secret search: PASS

Tracked files and Git history were searched for MapTiler key patterns, database-password patterns, secret-key assignments, and email patterns. No owner credential or committed secret was identified. `.env` is ignored and not tracked. Placeholder/test email values exist in `app/config.py`, `app/services/geocoding.py`, and tests; no secret value is reproduced here.

### Check 19 — XSS and logging audit: PASS

No `innerHTML` assignment was found in the application JavaScript; user/API content uses safe DOM text handling. The only `innerHTML` text found was a test assertion checking its absence. No standalone `console.log/debug/info/warn/error` or `print()` call logs coordinates, queries, or search text in app code. No application logger records request query strings. Flask/web-server access logging remains an external deployment concern.

### Check 20 — Environment-variable documentation and safe defaults: FAIL

The environment reads are documented across `.env.example` and `README.md`, including database, MapTiler, geocoder, cookie, and asset settings. However, `app/config.py:18` falls back to `development-only-change-me` for `SECRET_KEY`, and `app/services/geocoding.py:144` has a placeholder contact-email fallback. These are acceptable only for local development; production should fail closed or require explicit strong values. `SESSION_COOKIE_SECURE` is intentionally opt-in at `app/config.py:26` and must be `1` in HTTPS production.

### Check 21 — Nearby-search math and boundary rules: PASS

`app/services/places.py:26-40` uses Haversine distance and a longitude bounding-box scale based on `cos(latitude)`, with clamping for edge cases. `app/services/places.py:50` accepts only 5, 10, and 20 km; exact 5.0 inclusion and 5.01 exclusion are tested in `tests/test_phase2_geo.py::test_boundary_includes_5_0_km_and_excludes_5_01_km`. Ordering uses distance plus deterministic ID tie-break. Coordinates are validated at the API and database levels.

### Check 22 — Limiter/cache concurrency and TTL: PASS

`app/services/rate_limit.py` uses a database table with SQLite writer serialization and PostgreSQL conflict handling/row locking. `app/services/geocoding.py:103-131` returns unexpired cache entries without consuming the limiter, refreshes expired entries, and stores normalized query results only. Mocked concurrent and TTL tests pass. Expired rows are refreshed on demand; cleanup is operationally optional, not required for correctness.

### Check 23 — Security basics: PASS WITH DEPLOYMENT REQUIREMENTS

Cookies use HTTPOnly and SameSite Lax (`app/config.py:24-26`); secure cookies are enabled by `SESSION_COOKIE_SECURE=1`. Login `next` values are checked by `app/auth.py:58-68` and reject external schemes/hosts. Global CSRF protection and route-level tests pass. Provider failures are converted to safe responses, and error handling does not intentionally expose internals. Deployment must set a strong `SECRET_KEY`, secure cookies, and debug off; the fallback-secret issue is recorded under Check 20.

### Check 24 — TODO/dead-code and documentation consistency: FAIL

No TODO/FIXME/XXX markers were found. Exception-class `pass` statements and the malformed-cache branch `pass` in `app/services/geocoding.py:21,25,29,112` are intentional, not unfinished TODOs. Documentation inconsistencies remain:

- `docs/map/PHASE_2_REPORT.md:155` and `PHASE_2_STATUS.md:87` describe Redis as the planned limiter, while the later approved design and implementation use a database-table limiter first.
- `docs/map/PHASE_2_REPORT.md:156` and `docs/map/PHASE_3_REPORT.md:142` say public detail is JSON-only, which is historical and contradicted by the Phase 4 HTML detail implementation.
- `docs/map/PHASE_5_REPORT.md:158` says the Phase 5 change “will be committed” even though commit `59cc31d` already exists.
- `docs/map/PHASE_4_REPORT.md:162` says Phase 5 has not started; this is historical gate wording and is stale when read as a current project status.

### Check 25 — Browser/Playwright verification: SKIPPED

Playwright/Chromium was not installed and was not installed during this read-only audit. No browser test was run and no real MapTiler key was used. The repository contains browser specs under `tests/browser`, and the documented owner commands are in `docs/map/PHASE_5_REPORT.md:98-111`.

## Findings and recommended actions

1. **High — `app/config.py:18`**: the fallback `SECRET_KEY` is known and unsafe if deployed without environment configuration. Require a non-placeholder production secret or fail startup in production; keep the development fallback limited to an explicit development mode.
2. **Medium — `migrations/versions/0001_initial_map_schema.py:29,43` vs `app/models.py:24,42`**: Alembic autogenerate detects unique-index drift for admin usernames and place-type keys. Align the migration/index definitions, then run `db check` and the upgrade/downgrade/upgrade cycle on SQLite and PostgreSQL.
3. **Medium — `requirements.txt:1-8`**: dependency ranges are not lock-pinned. Add a tested constraints/lock file before production deployment to make CI and Render builds reproducible.
4. **Low — `docs/map/PHASE_2_REPORT.md:155-156`, `docs/map/PHASE_3_REPORT.md:142`, `docs/map/PHASE_5_REPORT.md:158`**: historical phase reports contain stale or contradictory status/design statements. Reconcile them before using the reports as operational documentation.
5. **Low — route coverage**: the built-in static-file route has no direct HTTP test. Add one if deployment asset serving is considered a release gate.

## Owner verification still required

- Run the PostgreSQL Phase 5 suite and separate migration database cycle with a real local/throwaway `TEST_DATABASE_URL`; do not paste credentials into chat.
- Install Chromium/Playwright and run the browser specs against a locally configured app; verify the public map with a real restricted MapTiler development key and the admin edit flow.
- Confirm production environment values: strong `SECRET_KEY`, `SESSION_COOKIE_SECURE=1`, debug off, restricted MapTiler key, commercial-compatible MapTiler plan, and a real geocoder User-Agent contact.

## Audit conclusion

Do not start Phase 6 until the Alembic drift and production-secret fallback are addressed, then rerun the full SQLite and PostgreSQL verification. Documentation cleanup and static-route coverage can follow if the team accepts them as lower-priority release hardening.
