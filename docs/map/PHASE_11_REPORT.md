# Phase 11 | Opening hours and emergency discovery

18 December 2026 · [Architecture and prompts](PETCARE_360_ARCHITECTURE.md) · [Phase 10](PHASE_10_REPORT.md)

## What changed

Guests can use **Emergency** on the map or open `/emergency` directly. The page works independently of WebGL and map tiles. It accepts an area or landmark, GPS on request, or manually entered coordinates. A visitor selects an optional animal and chooses a search location. GPS coordinates are rounded to four decimal places and submitted by POST. Directions links include the destination only.

The first search covers 5 km. Visitors can explicitly expand to 10 km and then 20 km. Results use straight-line distance. A fresh positive confirmation ranks first. Other eligible contacts appear under **Other contacts · call to check** or **Reported unavailable**. Each group shows up to 20 contacts ordered by distance and then branch ID. No ad, subscription or sponsorship field enters the query.

Search requires a public, active, unsuspended branch with an active type and category where assigned, a pin, a usable phone number, emergency capability and supported animals. A selected animal must match the emergency list. General service offerings do not grant emergency eligibility.

## Schedule and confirmation rules

| Input | Meaning |
|---|---|
| No schedule or blank weekday | Unknown, unless covered by an overnight shift |
| `closed` | No shifts starting that weekday |
| `09:00-13:00, 14:00-18:00` | Two local time intervals, inclusive start and exclusive end |
| `20:00-03:00` | Continues until 03:00 the following day |
| `00:00-24:00` | Full local day |
| `2026-12-25 closed` | Special date blocks all regular hours, including the previous night's carry |
| `2026-12-31 09:00-13:00` | Replaces that date's regular shifts |
| Missing, withdrawn, future or expired confirmation | Emergency status is Unknown |

Administrators use **Places → Availability** to enter checked schedules, time zone, capability and animals. The default time zone is `Asia/Karachi`. Python's `zoneinfo` evaluates local wall-clock minutes. The explicit `tzdata` dependency supplies time zones where system data is missing. Original hours text remains visible and never establishes a structured status.

After checking with the branch by phone, an administrator can update emergency capacity. A branch manager can also use **Business portal → Emergency status** after checking with the team. Staff cannot update it. A confirmation covers **all** emergency animals selected for the location. If capacity differs by animal, leave it unknown and have visitors call.

The server sets the source, UTC confirmation and expiry timestamps. The default window of **30 minutes** is a pilot choice. Set `EMERGENCY_FRESHNESS_MINUTES` based on the branch's ability to reconfirm. Zero disables live confirmation. A shorter setting limits current records immediately. The stored expiry bounds any longer setting. Changing emergency coverage, editing the branch profile, suspension, unpublishing and deactivation clear the current confirmation. Settings and confirmation actions appear in branch history.

The page shows when a team last confirmed and when that report expires. The browser moves expired contacts to the unknown group. Use **Refresh status** to fetch subsequent changes. Without JavaScript the page is a server snapshot and requires a refresh to recalculate status. Phone and directions links remain usable. Operational capacity can change at any time. Call before travelling.

## Data, files and compatibility

- `app/models.py` and `migrations/versions/0007_branch_availability.py` add one optional row per place. Weekly and special hours store structured day-to-interval mappings. The emergency fields store capability, animal keys, confirmed availability, source and UTC epoch seconds.
- `app/availability.py`, `app/services/availability.py` and `app/services/places.py` implement the pages, schedule evaluation and shared radius selection. The read-only endpoint `GET /api/places/<id>/availability` returns hours, emergency status, animal keys and timing information. Hidden listings return 404. Public detail HTML and availability responses use `no-store`. The original nearby, viewport and place JSON contracts are unchanged.
- Application wiring and invalidation touch `app/__init__.py`, `app/admin.py`, `app/providers.py`, `app/public.py`, `app/services/reviews.py`, `app/config.py`, `.env.example` and `requirements.txt`.
- UI changes cover the base, map, details, admin place list, business dashboard, hours editor, status partial and emergency templates, `app/static/css/petcare.css` and `app/static/js/availability.js`.
- Tests and guidance are in `tests/test_phase11.py`, `tests/browser/find_care.spec.mjs`, `scripts/verify_browser.py`, README, the playbook and this report. Earlier workspace changes remain in place.

## Verification

**Outcome — PASS for local acceptance using synthetic data.**

| Check | Environment and result |
|---|---|
| `python -m pytest -q --tb=short -p no:cacheprovider` | 118 passed on disposable SQLite and 118 on isolated PostgreSQL 17. The temporary PostgreSQL cluster was stopped. |
| Phase 11 tests | 12 passed covering local and overnight boundaries, special closures, malformed schedules, freshness, access, suspended branches, outage fallback, eligibility, wider radius and ranking independent of paid parameters. |
| `node --test --test-isolation=none tests_js/*.test.mjs` | 15 passed |
| `python -m scripts.verify_browser` | 13 passed in headless Chrome. Desktop admin updates, 360 px guest flow, simulated GPS acceptance and denial, manual lookup, call and directions targets, expired labels, no matches and explicit widening were checked. |
| Database migration | Clean upgrade, metadata check, downgrade to base, seeded 0006 upgrade, downgrade to 0006 and re-upgrade passed on both engines. Sample places including original hours, business mappings and owner rows matched. The new table was empty after re-upgrade. |
| Static checks | Python compilation, all 31 Jinja templates, JavaScript syntax and `git diff --check` passed. Guest emergency HTML returned 200 with no MapLibre dependency. |

## Rollout and rollback

1. Back up and restore to a separate copy. Install the updated requirements with the existing constraints. Rehearse `python -m flask --app run db upgrade 0007_branch_availability` and `python -m flask --app run db check` there. Existing branches initially show unknown hours and have no emergency coverage until configured.
2. Before collecting live confirmations, validate local schedules, callable numbers, supported animals and the confirmation window with participating locations. Browser geocoding, maps and GPS were simulated. Real calls, directions, live provider access and deployment were outside the authorized test scope.
3. To roll back, stop writes and preserve a backup including the new table. Rehearse `python -m flask --app run db downgrade 0006_provider_reviews` with the migration still available. Restore the matching Phase 10 application. Downgrade drops structured hours, special dates and current emergency settings and confirmations. Existing place data, original hours and review history remain. Reconfirm capacity if later re-enabling the feature.

The existing project database was left unchanged. Phase 12 has not started.
