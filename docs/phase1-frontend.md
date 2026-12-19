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

## Map integration adaptations (2026-12-19)
From Hamza's Map + Web Integration Report, adapted to the single app
(no reverse proxy / session bridge / sync API — the map already lives
in this app):
- `Clinic.latitude/longitude` (indexed, nullable) + migration
  `p7q8r9s0t1u2`; a clinic appears on Find a Clinic only once real
  coordinates are set. Admin sets them in Clinic Settings (pin picker
  or manual entry), or backfill with `flask geocode-clinics`
  (Nominatim, cached, 1 req/sec; set `GEOCODER_USER_AGENT` in prod).
- Real bookable clinics list first with a "Bookable clinic" badge;
  demo listings stay clearly labelled below them.
- Book buttons carry `clinic_id` (+ `doctor_id` from doctor window),
  validated server-side; login `next` preserves the choice.
- Public discovery rate-limited (Flask-Limiter); anonymous public
  pages `Cache-Control: public, max-age=300`, everything else no-store.

## Draw area, radius fallback, map pipeline (2026-12-19)
- Rightmove-style **Draw area** on `/find-a-clinic`: freehand polygon,
  Edit area (draggable vertices), Draw again, Clear area; list+pins
  filter to inside, with a "Showing X out of Y clinics" pill.
- **Radius 5/10/20 km** around the searched area or user location.
  No clinic inside → nearest-clinic fallback naming the exact distance,
  with 40 km / 50 km / show-all expansion and a nearby-city jump.
- The standalone 3D Map project stays **separate** (own code/DB). The
  connection is a pipeline: read-only `GET /api/map/clinics` feed here
  (public-safe; `X-Internal-Key` + `MAP_PIPELINE_API_KEY` unlocks sync
  fields), importer on the map side. Design:
  `../PetCare360-Map-Pipeline-Design.md`, importer: `../pipeline/`.
