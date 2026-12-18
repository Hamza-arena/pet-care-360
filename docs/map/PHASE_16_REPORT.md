# Phase 16 · Advanced 3D and mobile

19 December 2026 · PetCare 360 Map

## What changed

The map starts in 2D. A compatible building layer enables extrusion from the style's supplied heights. If the style lacks the building layer, 3D gives a tilted map with an explicit notice and a 2D control. Save Data, up to 2 GB of reported device memory or up to two logical processors select a conservative flat view. These are heuristics. Browsers that omit these hints still start in 2D. App-controlled camera changes respect the current reduced-motion preference.

Choose a pin to request verified entrance and parking notes. A verified outline enables **Highlight building**. The map draws a filled perimeter from that survey and zooms to it. Closing the preview, switching to List, changing the search or losing connectivity clears the selection. Escape returns keyboard focus to the marker. If no outline is available, the pin stays usable. Missing imagery and graphics failures offer List for phone, details and directions. Provider attribution remains on the map.

### Verification workflow and assumptions

1. An independent administrator opens **Places → Arrival**. The app checks the existing reviewer conflict rules and requires CSRF protection, explicit verification and a private source reference. Staff should check redistribution rights and physical access against authorised evidence. The app cannot validate the truth of that evidence.
2. Supply entrance or parking text, an outline, or a combination. Only one simple exterior ring is supported. Use 3–64 distinct corners plus the repeated start, in longitude then latitude order. The server rejects self-intersections, collinear corners, boundary pins, non-finite coordinates, out-of-range values and corners farther than 150 metres from the pin. Leave outlines blank for ambiguous footprints, facilities with multiple buildings or courtyards.
3. Approved details expire in 90 days and are suppressed when the branch name, address, city or pin no longer matches. Edits and withdrawals write review events. The 90-day lifetime and 150-metre limit are initial operating choices. The directory starts with no verified records.
4. Guests can read `GET /api/places/<id>/arrival` only for visible mapped branches. It returns the branch ID, name, coordinates and a nullable guide. The client checks the selected branch against the response and cancels pending work on dismissal. The public payload excludes the reviewer and evidence. Existing nearby, viewport and branch JSON contracts stay unchanged.

## Local performance

The same isolated app, local MapLibre assets, synthetic background style and 40 synthetic branches were used for both runs. The benchmark opens three fresh Chrome contexts per viewport with touch enabled at mobile width. It measures time from navigation to two animation frames after both the first result card and marker or cluster are in the DOM. It also measures two frames after requesting 3D and sums decoded first-party static resource bytes. These timings include local server and renderer scheduling. They do not measure completed camera motion, network tiles, physical phone performance or sustained frame rate.

The pre-change test sets median budgets of 3,500 ms for results plus pins, 500 ms for initial 3D response and 180,000 decoded first-party bytes. Run from the project root with the isolated browser setup in the README.

```powershell
$env:MAP_BENCHMARK = "1"
try { python -m scripts.verify_browser }
finally { Remove-Item Env:MAP_BENCHMARK }
```

| Viewport | First card and pin, ms | 3D response, ms | Local static bytes |
|---|---:|---:|---:|
| 1366 × 768 before | 678 | 17 | 97,183 |
| 1366 × 768 after | 525 | 19 | 105,823 |
| 360 × 800 before | 537 | 26 | 97,183 |
| 360 × 800 after | 539 | 27 | 105,823 |

Both medians meet the initial budgets. The desktop first-result median was 153 ms lower and mobile was 2 ms higher. Local assets grew by 8,640 bytes. Three samples per viewport are too few to attribute the desktop difference to the changes.

## PWA and offline behaviour

The local Chrome installation audit returned `in-incognito` and `no-manifest` in the isolated test context. No service worker was registered and Cache Storage was empty. A standalone installation package is deferred. A manifest, approved icons, hosting configuration and device testing would be needed for a supported install experience. This phase adds no service worker, persistent offline directory or prefetching. The app leaves public static asset caching to the browser. Dynamic responses use `Cache-Control: no-store`, including account and admin screens, search coordinates, arrival guides and emergency responses.

A loaded map shows a warning on loss of connectivity, stops pending searches, hides sponsored results and repeats the active location search on reconnect. A loaded emergency or branch page clears live capacity when offline or restored from browser history. Reconnection requires a fresh availability check. A fresh offline navigation may display the browser's own network error. The app does not store a private or emergency page for offline use.

## Evidence

| Check | Result |
|---|---|
| Full `python -m pytest -q` | 168 passed on disposable SQLite and 168 on disposable PostgreSQL 17 |
| Final arrival and emergency retest | 24 passed on each database after adding the response identity check |
| Alembic upgrade, downgrade, re-upgrade and schema checks | Passed on both engines. Populated pre-0012 branch and Lost & Found fixtures preserved. |
| `node --test --test-isolation=none tests_js/*.test.mjs` | 19 passed |
| `python -m scripts.verify_browser` | 23 passed in Chrome with real MapLibre, a mocked style and synthetic providers |
| Desktop and mobile benchmarks | Both passed before and after |
| Static checks | 49 Jinja templates compiled, Python compilation, new-file whitespace and `git diff --check` passed |

Browser coverage includes an administrator verifying a survey, a guest enabling and dismissing a real GeoJSON layer using the keyboard, focus return, zero-duration camera movement, a 320-pixel display, attribution, low-power mode, no matching outline, failed style loading, WebGL initialisation failure, offline status and emergency confirmation removal. The initial full Python suites ran before the final arrival response identity fields were added. The focused retests cover that change.

## Changed files

- Data and access rules in `app/models.py`, `app/services/arrival.py`, `app/admin.py`, `app/api.py`, `app/public.py`, `app/__init__.py` and `migrations/versions/0012_arrival_guides.py`.
- Interface in `app/templates/admin/places.html`, `app/templates/admin/arrival.html`, `app/templates/public/find_care.html`, `app/templates/public/place_detail.html`, `app/static/css/petcare.css` and `app/static/js/{arrival_layer,find_care,availability}.js`.
- Checks in `tests/test_phase16.py`, `tests_js/arrival_layer.test.mjs`, `tests/browser/find_care.spec.mjs`, `tests/browser/map_performance.spec.mjs` and `scripts/verify_browser.py`. Updated the README and architecture index. Existing edits and untracked UI work were preserved.

## Rollback and release decision

**PASS for local Phase 16 scope.** Revision `0012_arrival_guides` adds one table. No existing database was upgraded. For rollback, stop writes, back up the target and restore the previous application and static assets together. The new table may remain in place. If it must be removed, preserve any evidence or guides required and rehearse `python -m flask --app run db downgrade 0011_pet_notices` on a copy first. Downgrade deletes all arrival guides including private references. Review events remain in the existing history table.

No production deployment, live imagery, physical phone test or independent survey of a real branch was performed. Satellite, street imagery, tours and indoor maps remain deferred pending authorised assets and provider permissions. The next recommended check is a small one-city pilot with approved footprints and attribution, live style testing and a low-power physical phone. Confirm control placement, frame rate and first-result time with representative tiles and network conditions.
