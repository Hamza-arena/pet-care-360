# PetCare 360 3D Map — Phase 1 Report

## Phase status

Phase 1 is complete and ready for review. The project remains standalone in `D:\2\3d map`; the existing `pet_care_we_dev` clinic web application was not imported or changed.

## What changed

- Created a Flask application factory with SQLAlchemy, Flask-Migrate, and CSRF protection.
- Added environment-based database and MapTiler configuration.
- Added `AdminUser` with Werkzeug password hashing, session login/logout, same-site safe redirects, and a process-local failed-login limiter.
- Added a database-backed `PlaceType` table with UI and CLI creation; no types, admins, or places are seeded.
- Added a multi-place `Place` model with:
  - name and database-backed type;
  - latitude/longitude with application and database range validation;
  - address, city, phone, WhatsApp, opening hours;
  - `is_active`, `is_public`, and `bookable` flags;
  - optional HTTPS-only `booking_url`;
  - timestamps and indexes for coordinates, type, and visibility.
- Added reversible initial migration `0001_initial_map_schema`.
- Added admin UI for:
  - creating the first place;
  - editing a place;
  - deactivating a place;
  - creating the first place type when the database is empty.
- Added a MapLibre GL JS pin picker with:
  - 2D as the default mode;
  - click-to-place and draggable marker;
  - manually editable coordinates;
  - optional 3D pitch/bearing toggle;
  - optional building extrusion when the configured style exposes compatible building data;
  - MapLibre attribution control.
- Added setup documentation and workspace-safe pytest configuration.

## Files added or changed

Application and configuration:

- `app/__init__.py`
- `app/config.py`
- `app/extensions.py`
- `app/models.py`
- `app/security.py`
- `app/auth.py`
- `app/forms.py`
- `app/admin.py`
- `app/cli.py`
- `app/templates/**`
- `app/static/css/app.css`
- `app/static/js/place_picker.js`
- `run.py`
- `requirements.txt`
- `.env.example`
- `.gitignore`
- `pytest.ini`
- `README.md`

Database and tests:

- `migrations/alembic.ini`
- `migrations/env.py`
- `migrations/script.py.mako`
- `migrations/versions/0001_initial_map_schema.py`
- `tests/conftest.py`
- `tests/test_phase1.py`

Documentation:

- `docs/map/PHASE_1_REPORT.md`

## Exact verification commands and results

All commands were run from `D:\2\3d map`.

```text
python -m compileall -q app migrations run.py
PASS
```

```text
python -m pytest -q
7 passed in 2.63s
```

The first pytest attempt hit a Windows sandbox permission error in the host temporary directory. The test fixture was made workspace-local; the normal command above then passed. No production behavior was changed for that environment workaround.

Migration reversibility was verified with:

```text
python -m flask --app run db upgrade
python -m flask --app run db downgrade base
python -m flask --app run db upgrade
```

All three migration operations completed successfully. The migration creates only schema objects and contains no seed rows.

The registered routes were also inspected with `python -m flask --app run routes`; health, login, logout, place-type creation, place registration, edit, and deactivation routes were present.

## Acceptance checklist

- [x] Standalone map project; no dependency on `pet_care_we_dev`.
- [x] Multi-place schema from day one.
- [x] First clinic/place can be registered through the admin UI.
- [x] Admin account creation requires an explicit username and password; no default account/password.
- [x] Passwords are stored as hashes, never plaintext.
- [x] Session authentication is implemented.
- [x] CSRF is required on all POST forms.
- [x] Failed admin login attempts are rate-limited in the first phase.
- [x] Only authenticated admins can create, edit, or deactivate places.
- [x] Place types are database-backed and can be added without code changes.
- [x] Coordinates reject invalid latitude/longitude values.
- [x] Latitude and longitude must be supplied together for a registered place.
- [x] `booking_url` is optional and accepts HTTPS only.
- [x] Migration is reversible.
- [x] No fake/demo/admin/clinic seed data is created.
- [x] MapTiler style URL and API key are environment-configured and absent from committed source.
- [x] Map is 2D by default; 3D is optional and does not affect saving or coordinate logic.
- [x] Responsive admin form and empty state are included.

## Manual walkthrough

1. Copy `.env.example` to `.env` and set `SECRET_KEY`, `DATABASE_URL`, `MAPTILER_STYLE_URL`, and `MAPTILER_API_KEY`.
2. Run `python -m flask --app run db upgrade`.
3. Run `python -m flask --app run create-admin --username admin` and enter a password when prompted.
4. Start with `python -m flask --app run run --debug`.
5. Open `/admin/login` and sign in.
6. Open **Register a place**. Because the database has no seeded types, use **Create place type**, add `vet_clinic` / `Vet Clinic`, and return to registration.
7. Enter the clinic details, click the map to place the pin, verify the latitude/longitude fields, optionally enter an HTTPS booking URL, and save.
8. Confirm the clinic appears in the places list, edit it, then use the CSRF-protected **Deactivate** action.

## Known issues and next-phase boundaries

- The login limiter is process-local. A shared limiter suitable for multiple Render workers belongs in Phase 6.
- Public nearby search, Haversine distance, 5/10/20 km radius rules, results cards, and the public map page are not implemented in Phase 1; they belong to later gated phases.
- The 3D building layer is provider/style-dependent. Optional terrain and the public 2D/3D map experience belong to the map UI phase.
- The browser map requires a valid configured MapTiler style/API key for the basemap. Manual coordinate entry remains available if the style cannot load.
- Booking logic is intentionally absent. Later place details may use the stored external HTTPS `booking_url`, but there is no dependency on the clinic web application.
- A local Git repository was initialized for this standalone project and Phase 1 was committed as `bb1abe5` (`phase 1: add map foundation and place registration`).

## Phase gate

Phase 1 acceptance tests and migration checks pass. Per the phase-gate rule, work stops here until the owner sends `continue` to begin Phase 2.
