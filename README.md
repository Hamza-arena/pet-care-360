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

For PostgreSQL parity from `D:\2`, set a real throwaway PostgreSQL URL and use the verification script. Do not use the example `USER:PASSWORD@HOST/DBNAME` literally:

```powershell
$env:TEST_DATABASE_URL = "postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require"
& "D:\2\3d map\scripts\verify_postgres.ps1"
```

Replace every placeholder with the real connection values from Neon/PostgreSQL. The script rejects placeholder URLs, switches to the map project, runs its 38 tests against PostgreSQL, then runs migration upgrade, downgrade-to-base, and upgrade again against the same PostgreSQL URL.

## Tests

```powershell
python -m pytest -q
```

For the browser-independent JavaScript state/XSS tests, use Node's single-process mode in this Windows sandbox:

```powershell
node --test --test-isolation=none tests_js/*.test.mjs
```

The Phase 3 browser smoke spec is in `tests/browser/find_care.spec.mjs`. If Playwright is installed, run `npm install`, `npx playwright install chromium`, start Flask, and then run `npm run test:browser`. The current environment does not have Playwright or a browser installed.

Phase 1 includes CSRF-protected session auth, a process-local login limiter, coordinate/HTTPS validation, the place registration/edit/deactivation UI, and the MapLibre pin picker with a default 2D mode and optional 3D pitch/building layer. Phase 3 adds the public `/find-care` map UI, active type chips, URL state, privacy rounding, abort-safe nearby requests, and XSS-safe text rendering.
