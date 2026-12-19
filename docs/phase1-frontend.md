# Phase 1 frontend — local review

Branch: `feature/phase1-frontend-professional` (not deployed).

## What changed
- `/` pet-owner-first homepage with two doors: Find a Clinic / For Clinics.
- `/find-a-clinic` list-first discovery, MapLibre GL + OpenFreeMap tiles,
  area search, filters, demo listings (clearly labelled, replace before launch).
- `/clinics/<slug>` clinic profiles; the configured clinic keeps its full
  landing content at its profile URL.
- `/for-clinics` outcome-led marketing + `/pricing` reframed by clinic size.
- Public nav: Find a Clinic · For Clinics · Pricing · Login.
- Bootstrap/Icons/Tom Select/MapLibre vendored locally (no CDN dependency).

## Run locally
```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
DATABASE_URL=sqlite:///local.db .venv/bin/python run.py
```
Set `PETCARE360_WHATSAPP_NUMBER` (international format) to enable the
WhatsApp demo CTA; without it the CTA falls back to trial signup.

## Before any launch
- Replace demo listings with manually verified clinics.
- Confirm the real WhatsApp demo number.
- Known backend issues are untouched: sign-out session clearing and
  register-clinic blank page need separate fixes.
