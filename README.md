# PetCare 360 3D Map

Standalone multi-clinic/place discovery map. It does not import or depend on the existing clinic-management web application.

## Explore and search

Open `/find-care` to search by area, GPS or map pin. Radius results use straight-line distance. Choose **List** for a full page of results or **Map** to select pins and explore clusters. On phones drag the handle, press its arrow keys or tap to collapse and expand the panel.

**Search this area** runs an explicit rectangular query at the current zoom. Pan and zoom alone do not request places. The viewport endpoint accepts south, west, north, east and optional type, limit and offset. The maximum span is two degrees per axis and each page has at most 100 places. Clusters count loaded places only. Selecting a radius switches to a circle around the last searched rectangle's center. See [Phase 7 behavior and verification](docs/map/PHASE_7_REPORT.md).

## Opening hours and emergency care

Open **Emergency** on the map or visit `/emergency` as a guest. Select an animal if needed and choose an area, GPS or coordinates. The search starts at 5 km. Expand it to 10 km and then 20 km explicitly. Recently confirmed teams appear first, with separate groups for unknown and unavailable contacts. Call to confirm before travelling.

In **Admin → Places → Availability**, enter verified hours in the branch time zone. Use `09:00-13:00, 14:00-18:00` for split shifts, `20:00-03:00` for overnight service, `00:00-24:00` for a full day or `closed` for a day off. Blank days are unknown. A special date such as `2026-12-25 closed` overrides the entire local day. Existing hours text is preserved.

Configure emergency coverage and supported animals separately. An administrator after a phone check or the approved branch manager can confirm capacity. Set `EMERGENCY_FRESHNESS_MINUTES` to control the window. The default is 30 minutes. Public status is available on the listing and at `/api/places/<id>/availability`. See the [Phase 11 report](docs/map/PHASE_11_REPORT.md).

## Appointments

In **Admin → Places → Bookings**, choose a booking method for a branch. Existing branches keep their original contact or HTTPS link behavior until configured. Following an external link creates no appointment in the map.

- **Internal booking** lets an administrator or the approved branch manager offer individual start times and set capacity. A signed-in owner opens the listing, chooses a time and confirms it. Open **My account → Appointments** to reschedule, cancel or view history. Assigned branch teams can record attendance from **Business portal → Appointments**.
- **Connected clinic** uses a branch-specific adapter for availability and confirmation. No live adapter is bundled. Requests remain pending until a matching clinic response arrives. Use **Check clinic status** or run `python -m flask --app run reconcile-appointments` to check active requests. The command can retry missing requests using their original keys.

See the [Phase 12 report](docs/map/PHASE_12_REPORT.md) for states, concurrency checks, adapter requirements and rollback.

## Visit reviews

After the branch or clinic records a completed appointment, open **My account → Appointments → Details → Review this visit**. Choose 1–5 stars and describe your experience. Use **My reviews** to edit an existing review, check a decision or appeal a hidden review. Keep private details out of public text.

Branch details show the average and number of visible reviews. The page labels samples below five reviews as limited feedback. Signed-in visitors can report a review or response. Managers can reply through **Business portal → Visit reviews**. Business owners can also choose **Manage branch responses** on the listing. Administrators handle reports and appeals under **Visit feedback**.

Read the [Phase 13 report](docs/map/PHASE_13_REPORT.md) for eligibility, privacy, moderation, verification and rollback.

## Business analytics and sandbox plans

Open **Business portal → Business analytics** for all locations you own. Use **Branch analytics** for a single branch. Managers and staff see only their assigned branches. Reports include visible listing impressions, profile views, contact clicks, new booking requests and first confirmations. The Free plan covers the last 7 UTC days. Plus adds 30 and 90 day reports.

An independent administrator can open **Directory → Sandbox plan** and simulate 30 days of Plus. No real billing service is connected. Sponsored cards are disabled by default. In an isolated test environment set `SPONSORED_PLACEMENTS_ENABLED=1`, restart the app and choose an eligible public branch in the sandbox plan. The separate **Sponsored** card appears only when that branch matches the current results. Organic order, verification and emergency discovery stay independent.

See the [Phase 14 report](docs/map/PHASE_14_REPORT.md) for counting rules, privacy limits, test coverage and rollback.

## Multilingual search and Lost & Found

Use **Search by phrase** on `/find-care` to preview and edit English, Urdu and Roman Urdu filters. Nearby results default to distance. Scheduled opening hours are an optional ordering. AI is disabled.

After installing the updated requirements and migrating, set `LOST_FOUND_ENABLED=1` and restart to enable `/lost-found`. The board defaults to off. Notices require moderation, and area alerts are simulated in the account. Arrange regular cleanup with `python -m flask --app run purge-notices`. See the [Phase 15 report](docs/map/PHASE_15_REPORT.md) for the evaluation set, photo limits, retention and rollback.

## Arrival guidance and 3D

Start in 2D or choose **3D** for a tilted view. Select a pin and use **Highlight building** when its outline has been verified. Escape closes the preview. The **List** view keeps branch details and directions accessible when the map cannot load.

An independent administrator can open **Places → Arrival** to verify entrance notes, parking and an authorised single-building outline. Guidance is hidden after 90 days or a change to the branch location. See the [Phase 16 report](docs/map/PHASE_16_REPORT.md) for geometry checks, local performance measurements, offline behaviour and provider limits.

## Local setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -c constraints.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Set `APP_ENV=development` locally. Use a random `SECRET_KEY` for stable sessions, a local `DATABASE_URL`, and a MapTiler Cloud development key in `.env`. Missing or example keys in development create a temporary key per app, so restarting invalidates sessions.

The default mode is production. Missing, blank and known example keys fail startup before database initialization. Supply a unique random production key through the deployment secret store. Testing mode requires a testing app configuration. See the [Phase 6 release checklist and rollback](docs/map/PHASE_6_REPORT.md).

```text
MAPTILER_STYLE_URL=https://api.maptiler.com/maps/streets-v2/style.json
MAPTILER_API_KEY=your-development-key
```

MapTiler API keys are visible to the browser. Restrict production keys by domain/referrer. Production must use a MapTiler plan whose terms allow commercial use. The map provider remains configurable through the style URL.

Area-name search is server-side only. The default Nominatim adapter uses `GEOCODER_URL`, sends `GEOCODER_USER_AGENT` (set it to an identifying value with a real contact email), restricts requests to Pakistan with `countrycodes=pk`, caches normalized results, and enforces a shared database-backed global limit of one provider request per second. Change `STATIC_ASSET_VERSION` on each deploy to make browsers fetch fresh CSS/JS files.

Run the reversible migration, create an admin, and add the first database-backed place type:

```powershell
python -m flask --app run db upgrade
python -m flask --app run create-admin --username admin
python -m flask --app run create-place-type --key vet_clinic --label "Vet Clinic"
python -m flask --app run run --debug
```

Open `http://127.0.0.1:5000/admin/login`. After sign-in, use **Register a place**. The first place can be one clinic; the same registry supports many places. No clinic or admin account is seeded automatically.

## Pet owner accounts

The current application requires database revision `0012_arrival_guides`. Back up existing data and rehearse migrations against a copy before upgrading. Existing admin accounts and the branch directory are independent of pet owner accounts.

Open `/account/register` to choose a username and a password with at least 12 characters. The account dashboard at `/account` provides private pet profiles, saved places and map preferences. Save a branch from its public details page. If the branch becomes unavailable, the dashboard hides its details and offers to clear unavailable favorites.

Guest search and contact actions stay public. Owner sign-in uses `/account/login` and administrators continue using `/admin/login`. Registering an owner grants no business or admin permissions. See [Phase 9 verification and rollback](docs/map/PHASE_9_REPORT.md).

## Business portal and review

1. Sign in with a personal account and open **My account → Business portal** at `/business`. Register a business with its first location, or use **Claim this branch** on an existing listing. Attach a redacted PDF, JPEG or PNG up to 2 MiB.
2. An independent administrator opens **Reviews** at `/admin/reviews`, checks the evidence and records a decision with a reason. Applicants can revise returned requests from their history.
3. New branches start private. Administrators use **Manage publication** to publish, unpublish, suspend or restore a branch. Approval of an existing claim preserves its visibility.
4. Managers grant staff access by account username. Managers and staff can propose profile and service changes for their own branch. Visitors can report incorrect information on any public listing.

Read the [Phase 10 access rules, evidence safeguards and rollback instructions](docs/map/PHASE_10_REPORT.md) before accepting real documents.

## Business directory

Phase 8 introduced revision `0004_business_directory`. The migration links each old place to its own business, including private and unpinned records. Place IDs, visibility, links and branch-specific fields stay in place. See the [Phase 8 report](docs/map/PHASE_8_REPORT.md) for reconciliation and rollback.

1. In **Admin → Directory**, add categories, services and animal types. In **Place types**, assign an optional parent category to each type.
2. Register or edit a place. Pick an existing business or create one. Set the location, contact details and hours for that branch. Check each service and animal combination it supports.
3. Review possible duplicates from Directory. Locations are never automatically combined. To group distinct unmanaged branches, assign the same business on each branch form. Managed branches cannot be transferred here.
4. In **Find care**, choose a category, animal and services. Every requested service must match that animal at the same branch. Unfiltered searches still include older locations without offerings.

Use `python -m flask --app run backfill-businesses` only for unmapped imports after migration. It reports total, linked and newly created counts. Run with a single writer and verify a repeat reports `created=0`.

### If the terminal is at `D:\2`

The map project is a separate folder whose name contains a space. Use quoted paths, and target only its tests so pytest does not collect the separate `pet_care_we_dev` application:

```powershell
python -m flask --app "3d map/run.py" db upgrade
python -m pytest "3d map/tests" -q
```

Alternatively, change directory first:

```powershell
Set-Location "D:\2\3d map"
python -m flask --app run db upgrade
python -m pytest -q
```

For PostgreSQL parity from `D:\2`, use two databases: `TEST_DATABASE_URL` is the test database (for example `map_test`), while the verification script freshly recreates a separate migration database (for example `map_test_migrations`). This prevents the test fixture's schema from leaving an `alembic_version` row that interferes with the migration downgrade. The PostgreSQL account must be allowed to create/drop the separate migration database and terminate connections to it.

Use a real throwaway PostgreSQL URL; do not use the example `USER:PASSWORD@HOST/DBNAME` literally:

```powershell
$env:TEST_DATABASE_URL = "postgresql://postgres:YOUR_PASSWORD@localhost:5432/map_test"
# Optional; otherwise the script uses <test_database>_migrations.
$env:MIGRATION_DATABASE_NAME = "map_test_migrations"
& "D:\2\3d map\scripts\verify_postgres.ps1"
```

Replace the password/host/database with real values and keep credentials out of chat. The script rejects only the literal example values `REAL_USER`, `REAL_PASSWORD`, `REAL_HOST`, `REAL_DB`, and `ACTUAL_*`. It runs the Python suite against the test database, then runs migration upgrade, downgrade-to-base, and upgrade again against the freshly recreated migration database before dropping that temporary database.

## Tests

```powershell
python -m pytest -q
```

For the browser-independent JavaScript state/XSS tests, use Node's single-process mode in this Windows sandbox:

```powershell
node --test --test-isolation=none tests_js/*.test.mjs
```

For isolated browser verification run `npm ci`, then `npx playwright install chromium` or set `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` to an installed Chrome executable. Run `python -m scripts.verify_browser` from this directory. The launcher creates an in-memory database, a temporary admin and a test place. The browser uses local MapLibre assets and a synthetic style. This check does not validate live tiles or geocoding.

To target a running test app, `npm run test:browser` uses `BASE_URL` (default `http://127.0.0.1:5000`). Set a test style URL ending in `/style.json` and supply synthetic `MAP_ADMIN_USERNAME`, `MAP_ADMIN_PASSWORD` and `MAP_EXISTING_PLACE_ID` for the admin check. Prefer the isolated launcher.

Phase 1 includes CSRF-protected session auth, a process-local login limiter, coordinate/HTTPS validation, the place registration/edit/deactivation UI, and the MapLibre pin picker with a Pakistan default view. Phase 3 adds the public `/find-care` map UI, active type chips and radius state, URL state, privacy rounding, abort-safe nearby requests, and XSS-safe text rendering. Phase 4 adds highlighted results, radius suggestions, marker/card synchronization, HTML place details, actions, and conditional external booking links. Phase 5 adds submit-only Pakistan area search through a server-side geocoder proxy, database caching, and a shared database limiter.
