# PetCare 360 3D Map — Phase 0 Report

## Scope confirmed

This is a standalone map project in `D:\2\3d map`.

The existing `pet_care_we_dev` clinic-management web application is out of scope for this project. This project will not change or depend on its clinic, appointment, auth, billing, or booking code.

The product will support multiple clinics/places from the beginning, while the first usable flow will be:

1. Register one clinic/place.
2. Save its map location and public details.
3. Display that clinic on the map.
4. Keep the data model and APIs ready for additional clinics.

There will be no fake/demo clinic rows in the product. Empty states will be shown until the first real clinic is registered.

## Repository inspection

The `3d map` folder was empty at the start of Phase 0. There are currently:

- no application code;
- no package manifest or virtual environment;
- no database or migration history;
- no authentication or admin roles;
- no map provider configuration;
- no tests or CI configuration;
- no deployment configuration.

Therefore, there is no existing single-clinic implementation to preserve and no existing booking flow to integrate. The first implementation must establish the project foundation.

## Recommended architecture

### Frontend

- Vite-powered vanilla JavaScript application.
- MapLibre GL JS for the interactive map and 3D-capable rendering.
- Responsive map layout with a search/control panel and result cards.
- Provider/style URL supplied by environment configuration.
- No API key committed to the repository.

### Backend

- Small Flask JSON API for clinic/place registration and nearby search.
- SQLAlchemy models and Alembic/Flask-Migrate migrations.
- PostgreSQL-compatible schema, with SQLite available for local tests.
- The backend will own validation, visibility rules, and distance calculations.

### Initial entities

The first schema should be designed for many places even though the first walkthrough creates one:

- `places`: name, type, latitude, longitude, address, city, phone, WhatsApp, active/public flags, bookable flag, opening-hours JSON/text, timestamps.
- `place_types`: database-backed type values such as vet clinic, pet store, grooming, and 24/7 emergency.
- `admin_users` or a minimal protected admin mechanism for registering/editing places.

The map UI will not hard-code the clinic count. It will consume the API and show either one result, many results, or an empty state.

## Important 3D-map decision

The supplied product notes describe Leaflet + OpenStreetMap tiles, which is a 2D map stack. Because this project is explicitly named `3d map`, the recommended implementation is MapLibre GL JS with a 3D-capable style. The base map provider/style must be selected before Phase 1 because tile/style terms and configuration differ from plain Leaflet.

The provider URL will remain configurable so it can be changed without rewriting the map feature. Any provider attribution will always be visible. Development may use an allowed free provider; production use must follow that provider's commercial terms.

## Proposed phases for this standalone project

### Phase 1 — Foundation and first clinic registration

- Create the Flask/API + frontend project skeleton.
- Add environment configuration and health endpoint.
- Add place/place-type models and reversible migration.
- Add protected admin form/API to register one clinic/place.
- Add coordinate validation and map pin selection.
- Tests for validation, registration, permissions, and migration.

### Phase 2 — Nearby search API

- Add Haversine distance calculation and bounding-box prefilter.
- Add 5/10/20 km radius validation, type filtering, sorting, and visibility rules.
- Add API tests for boundaries, invalid input, ordering, and empty results.

### Phase 3 — Map UI

- Render the configurable 3D-capable map.
- Add search/pin placement, radius controls, type chips, current location, and clear state.
- Add marker/popup rendering and responsive layout.
- Add frontend tests and a browser smoke test.

### Phase 4 — Results and clinic/place details

- Highlight the three nearest results.
- Add show-more behavior and marker/card synchronization.
- Add detail view with call, WhatsApp, and directions actions.
- Keep booking out of this standalone map project unless separately requested.

### Phase 5 — Area-name search

- Add submit-only server-side geocoding adapter.
- Cache results, enforce a shared 1 request/second provider limit, restrict to Pakistan, and provide pin-drop fallback.

### Phase 6 — Polish and release readiness

- Race-safe clear behavior, accessibility, privacy, security, rate limits, query performance, deployment docs, smoke tests, and final verification.

## Risks and assumptions

1. A true 3D map needs a map style/provider that supports globe, terrain, or 3D buildings. OSM data alone does not provide a hosted production style or tile SLA.
2. Since this project is separate from the clinic web, appointment booking will not be connected automatically. The map can expose a future `bookable` field and detail action, but booking integration requires a separate API contract.
3. A registration screen needs an authentication decision. The first implementation can use a single local admin account/configured secret, but production should use proper user accounts and CSRF protection.
4. No clinic seed data will be created. The first clinic must be entered through the registration UI/API.

## Approved decisions after Phase 0 review

- “3D map” means MapLibre GL JS with a 2D/3D toggle, 2D default, optional pitch/tilt, provider-dependent 3D buildings, and optional terrain. No feature may depend on 3D; 2D must remain fully functional.
- MapTiler Cloud is the development provider. Style URL and API key come from environment variables, never source control. Production must use a commercially permitted plan and a domain/referrer-restricted key. The provider remains swappable.
- Scope is clinic/place registration and nearby discovery only. Booking logic stays outside this project. Places may have an optional HTTPS `booking_url` for a future external button.
- Admin auth uses an `admin_users` table with hashed passwords, the `flask create-admin` CLI command, session auth, CSRF protection, and rate-limited login. No admin account or default password is seeded.
- The approved phase plan splits security/performance into Phase 6, deployment into Phase 7, and full verification/final reporting into Phase 8. The original phase gates and 15-point verification checklist remain in force.

Phase 0 was approved by the owner. Phase 1 may proceed and must stop after its report and passing tests until the owner says `continue`.
