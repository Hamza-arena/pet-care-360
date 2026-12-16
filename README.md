# PetCare 360 3D Map

Standalone multi-clinic/place discovery map. It does not import or depend on the existing clinic-management web application.

## Phase 1 local setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set a real random `SECRET_KEY`, a local `DATABASE_URL`, and a MapTiler Cloud development key in `.env`:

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

The Phase 3/4/5 browser smoke spec is in `tests/browser/find_care.spec.mjs`. If Playwright is installed, run `npm install`, `npx playwright install chromium`, start Flask, and then run `npm run test:browser`. The default browser base URL is `http://127.0.0.1:5000`; override it with `$env:BASE_URL` when needed. The current environment does not have Playwright or a browser installed.

Phase 1 includes CSRF-protected session auth, a process-local login limiter, coordinate/HTTPS validation, the place registration/edit/deactivation UI, and the MapLibre pin picker with a Pakistan default view. Phase 3 adds the public `/find-care` map UI, active type chips and radius state, URL state, privacy rounding, abort-safe nearby requests, and XSS-safe text rendering. Phase 4 adds highlighted results, radius suggestions, marker/card synchronization, HTML place details, actions, and conditional external booking links. Phase 5 adds submit-only Pakistan area search through a server-side geocoder proxy, database caching, and a shared database limiter.
