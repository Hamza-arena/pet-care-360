# Phase 7 | Map and discovery

[Architecture and roadmap](PETCARE_360_ARCHITECTURE.md) · [Phase 6 baseline](PHASE_6_REPORT.md)

## What changed

- The public map now has Map and List views, category pins, clusters, a location preview with phone and directions when available, and a mobile results sheet. Drag or use the handle's arrow keys to move between collapsed, half and full heights. Tap the handle to collapse or reopen.
- A result's **Show on map** action opens its preview. Selecting a pin highlights the matching result. A cluster zooms toward its members. Locations sharing coordinates stay accessible in a chooser. The marker labels are restored after MapLibre assigns its generic label.
- Area search, GPS and pin selection use the existing 5, 10 and 20 km radii. A missing or incomplete URL origin no longer starts an accidental search at latitude and longitude zero. Clearing cancels scheduled requests and invalidates late geocoder, location and search callbacks.
- **Search this area** takes the current map bounds once. Camera motion updates visible clusters locally. It does not submit a new place query. Returning to a radius uses the previous search rectangle's center. Selecting a new point uses that point.
- Search mode, area bounds or rounded origin, category, page offset and list mode are represented in the URL. Browser Back from details restores the search. The popup, exact camera angle and sheet height are transient.
- The default is 2D. Optional 3D building rendering still depends on the provider's style. Switching back to 2D hides the extra building layer. List search and contact links remain available when the map library fails.

## API and design decisions

`GET /api/places/viewport?south=31.4&west=74.2&north=31.6&east=74.5`

The endpoint requires ordered, finite coordinates within geographic ranges. Optional parameters are `type`, `limit` (1–100) and nonnegative `offset`. The initial rectangle limit is two degrees per axis. Larger searches request more zoom. Crossing the antimeridian is unsupported. In tilted or rotated views the query uses the enclosing geographic rectangle.

Only active public places with coordinates and active categories qualify. Inclusive boundaries, name then ID sorting and database pagination give repeatable pages for unchanged records. The response contains `results` and `total_count`. Viewport results have `distance_km: null` because the selection is a rectangle. Nearby results retain their existing straight-line distances and detail URLs.

Each map page loads at most 100 locations. Grouping uses a 46-pixel screen separation at the current projection. Cluster counts cover the loaded page. The list reports the result range and has previous and next page controls. Filters start a new first page. Availability and emergency capability remain outside Phase 7.

## Implementation and verification

**Local result — PASS.** Both Python runs used the constrained Phase 6 environment. The PostgreSQL fixture used a newly created disposable database and the temporary server was stopped after the suite. Tests with explicit in-memory configurations retained SQLite.

| Command | Environment | Result |
|---|---|---|
| `python -m pytest -q --tb=short -p no:cacheprovider` | SQLite | 86 passed |
| Same Python suite | PostgreSQL 17 | 86 passed |
| `node --test --test-isolation=none tests_js/*.test.mjs` | Node | 13 passed |
| `python -m scripts.verify_browser` | Chrome / Playwright | 8 passed |

| Scope | Files |
|---|---|
| API and visibility | `app/api.py`, `app/services/places.py` |
| Search, rendering and panel | `app/static/js/find_care.js`, `find_care_state.js`, `find_care_render.js`, `discovery.js` |
| UI | `app/templates/public/find_care.html`, `app/static/css/petcare.css` |
| Tests | `tests/test_phase7.py`, `tests_js/discovery.test.mjs`, `tests/browser/find_care.spec.mjs` |

The browser suite ran in headless Chrome against a local Flask app with fake admin credentials and synthetic listings. Local MapLibre used a background-only test style. Scenarios covered desktop and tablet dimensions, 320–390 px widths, pointer drag and keyboard operation, category/radius changes, selection, overlapping pins, URL restoration, admin coordinates, GPS denial, failed geocoding, empty results, cancellation and pagination with 101 records.

## Release and rollback

Real tiles, live geocoding, building data and a physical touch device still need staging verification. No API key, production database or external booking system was used. No deployment was made.

There is no schema change. To roll back, restore the previous API, services, public template, JavaScript and CSS together. Keep Phase 6 fixes and the earlier UI theme. Refresh the static asset version on deployment and verify radius search and public place details.
