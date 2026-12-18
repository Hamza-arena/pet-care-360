# Phase 14 | Business analytics and sandbox plans

18 December 2026 · [Architecture and prompts](PETCARE_360_ARCHITECTURE.md) · [Phase 13](PHASE_13_REPORT.md)

## Reports and permissions

Business owners open **Business portal → Business analytics** at `/business/<business_id>/analytics`. It combines eligible events for the business and its currently linked branches. The comparison lists each location's views, contact clicks and first confirmations. Choosing a branch opens its dedicated report.

Branch managers and assigned staff can open **Branch analytics** at `/business/places/<place_id>/analytics`. The server checks their current membership. The URL determines the branch. Only the business owner gets the business-wide report. Editing a query string cannot broaden access. Both dashboards use private, non-cacheable responses.

Reports use UTC calendar days including today. All seven counters are shown even when there is no activity. The daily profile chart has a text alternative. The Free plan covers 7 days. An active sandbox Plus plan also unlocks 30 and 90 days. These are pilot defaults.

## Counting rules

| Metric | When it counts | Duplicate handling |
|---|---|---|
| Listing impression | At least half a result or popup card is visible in a foreground document | Once per branch and placement type per page load. Organic and sponsored cards count separately. |
| Profile view | The public detail page becomes visible | Once per document. A new page load can count again. |
| Call, WhatsApp and directions | Activation of the corresponding contact link on a discovery card or profile | One event per click. Retries reuse its delivery ID. These figures do not establish a completed call, message or trip. |
| Booking request | A new internal or connected appointment request is committed | Once per appointment. Failed local reservations, edits, external links and duplicate submissions do not add requests. |
| Confirmed appointment | The first local confirmation or accepted clinic confirmation for a tracked request | Once per appointment, including after retries, repeated clinic events or rescheduling. Pending and declined requests do not count as confirmations. |

Request and confirmation counts belong to the UTC day of each milestone. Later cancellations leave those historical counts intact. A request can be confirmed in another period. Use the appointment schedule for current occupancy. No historical booking backfill runs. Confirmation events use the business recorded at request time.

The business and branch keys are captured when measuring activity. Both keys are checked in reports. If a location moves to another business, its earlier events are not disclosed to the new business. Activity from branches without a business mapping is omitted.

## Privacy and data quality

- The browser sends batches of up to 40 events to `POST /api/metrics`. Each event passes an allowlist for a random delivery ID, branch ID, source and action. Extra fields and browser attempts to submit booking milestones are rejected.
- The database stores only a SHA-256 deduplication key, business ID, branch ID, UTC date, action and source. It stores no visitor account, contact number, precise location, raw query, appointment reference or session ID in the metrics table. The script requests origin-only referrers. The request still uses the application's normal session and CSRF protection.
- A uniqueness constraint handles retries atomically. Browser events use random per-event IDs and one retry for a connection error or server failure. Booking events use separate deterministic keys inside the same transaction as the booking milestone.
- Browser activity is best effort. Disabled scripts, privacy controls, network failures and blockers may reduce counts. The client respects Global Privacy Control and Do Not Track. Administrators and emergency screens receive no tracking script. Use these counts for activity reporting only.
- The process-local request limit uses the remote address in memory. It is separate from analytics storage. Before live rollout, review proxy and access logs, retention, consent, abuse monitoring and multi-worker throttling. Browser-generated interactions can be simulated. There is no automatic deletion job.

## Sandbox plan and placement

An administrator without a known ownership or branch conflict can open **Directory → Sandbox plan** at `/admin/businesses/<business_id>/plan`. The simulator creates 30 days of Plus, allows immediate cancellation and records the last administrator. Activation and cancellation never charge a card. There are no payment credentials, invoices, real subscriptions or automated renewals.

1. Sponsorship is off by default. Enable `SPONSORED_PLACEMENTS_ENABLED=1` only in a test environment and restart the application.
2. On an active plan, select one eligible branch or choose **No placement**. The server checks business ownership and public visibility.
3. Nearby and viewport searches may ask for `include_sponsored=1`. The server selects the first eligible subscribed branch already present on that result page. When available it returns a separate `sponsored` field. The map renders a labeled card above the results. Its normal listing stays in position. No organic result, count, sort key or pin is changed.
4. Expiry, cancellation, loss of eligibility or disabling the flag prevents future placements. The open page removes the placement when the returned lifetime runs out. Other changes take effect on a fresh search. Verification, public listing approval, emergency ordering and eligibility do not depend on plan state.

## Implementation

- Data and services — `app/models.py`, `migrations/versions/0010_business_metrics.py`, `app/services/metrics.py`, `app/services/booking.py` and `app/services/clinic.py`.
- Access, configuration and API — `app/analytics.py`, `app/__init__.py`, `app/auth.py`, `app/public.py`, `app/api.py`, `app/config.py` and `.env.example`.
- Interface — `app/templates/analytics/`, the base template, admin directory, business dashboard, map and place detail templates, `app/static/css/petcare.css`, `app/static/js/metrics.js` and `app/static/js/find_care.js`.
- Verification and guidance — `tests/test_phase14.py`, `tests/browser/find_care.spec.mjs`, `scripts/verify_browser.py`, README, the roadmap and this report. Earlier workspace edits were preserved.

## Verification

**Outcome — PASS for local acceptance with simulated billing.**

| Check | Environment and result |
|---|---|
| `python -m pytest -q --tb=short -p no:cacheprovider` | 150 passed on disposable SQLite and 150 on isolated PostgreSQL 17. The temporary PostgreSQL server was stopped. |
| Phase 14 focused tests | 9 passed on SQLite after the UTC display fix. Scenarios covered retry keys, validation, private fields, empty reports, access scope, transfers, expiry, cancellation, ads, emergency exclusion and booking reconciliation. |
| `node --test --test-isolation=none tests_js/*.test.mjs` | 15 passed |
| `python -m scripts.verify_browser` | Final run passed all 17 tests. Desktop sandbox activation, a separate sponsored result, a deliberately failed metrics request and retry, contact clicks with navigation blocked, and the 360 px mobile dashboard used synthetic data. |
| Migration and rollback | SQLite and PostgreSQL passed clean upgrades, downgrade to base, seeded upgrade from 0009, downgrade to 0009 and re-upgrade. Schema checks were clean. Sample place data, business mapping, personal account, booking settings, appointment and review rows matched. |
| Static checks | Python compilation, 47 Jinja templates, JavaScript syntax and `git diff --check` passed. |

The initial Chrome run exposed a missing UTC zone file when rendering an active sandbox plan, and a separate provider workflow timed out. The expiry display now uses the built-in UTC time zone. A focused assertion covers the active plan page. Both scenarios passed on the final browser run.

## Rollout and rollback

1. Back up the database and test restoration on a separate copy. Rehearse `python -m flask --app run db upgrade 0010_business_metrics` and `python -m flask --app run db check`. Keep sponsorship disabled until placement testing is intended.
2. To stop sponsorship, set `SPONSORED_PLACEMENTS_ENABLED=0` and restart the app. This preserves reports and plan records.
3. For a full rollback, stop writes and back up the new tables. Rehearse `python -m flask --app run db downgrade 0009_visit_reviews` against a copy and restore the matching Phase 13 code. Downgrade drops `business_metrics` and `sandbox_subscriptions`, including delivery keys. Historical analytics cannot be recovered without a backup.

The original project database and separate clinic application were left unchanged. No live provider, payment, deployment or real customer data was used. Phase 15 remains separate.
