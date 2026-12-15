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

## Tests

```powershell
python -m pytest -q
```

Phase 1 includes CSRF-protected session auth, a process-local login limiter, coordinate/HTTPS validation, the place registration/edit/deactivation UI, and the MapLibre pin picker with a default 2D mode and optional 3D pitch/building layer.
