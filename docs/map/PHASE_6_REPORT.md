# Phase 6 | Production readiness

17 December 2026 · [Architecture and prompts](PETCARE_360_ARCHITECTURE.md) · [Prior audit](AUDIT_REPORT.md)

**Decision** — Local implementation and isolated checks passed. Production release remains pending staging verification. No deployment, live migration or provider request was made. The development database and existing UI edits were left in place.

## Changes

- `app/config.py`, `app/__init__.py`, `.env.example` — Load dotenv before reading configuration. Default to production. Reject missing, blank and known example secrets before database initialization. Generate a temporary random key only in development or configured testing. A supplied key is preserved. Validation cannot establish how randomly an operator chose a key.
- `app/models.py`, `migrations/versions/0003_remove_redundant_indexes.py` — Revision 0001 already created unique constraints on admin usernames and place-type keys. The models requested unique indexes while 0001 also installed ordinary indexes. Revision 0003 checks both constraints and ordinary indexes before removing redundant lookups. The models now describe the retained unique constraints. Existing revisions, IDs, data and API contracts remain unchanged.
- `migrations/alembic.ini`, `scripts/verify_postgres.ps1` — Explicit Alembic path separator and schema checks after migration upgrades. This run used separate disposable databases directly. The database recreation helper was not run.
- `constraints.txt`, `package.json`, `package-lock.json`, `.gitignore` — Pin the tested Python environment and browser test dependencies. Keep local dependencies and test output outside version control.
- `tests/test_phase6.py`, `tests/test_phase1_gates.py` — Cover startup modes, unsafe keys, static assets, uniqueness and migration behavior. Bind test timestamps using explicit SQLAlchemy types.
- `playwright.config.mjs`, `tests/browser/find_care.spec.mjs`, `scripts/verify_browser.py` — Run headless browser checks with a disposable admin, in-memory SQLite, installed MapLibre and synthetic map style. Match exact button names to distinguish search and radius suggestions.

## Test evidence

| Check | Environment | Observed result |
|---|---|---|
| Baseline schema check | SQLite at 0002, before fixes | Reproduced both index mismatches |
| Clean dependency install | Windows, Python 3.14.7, uv and constraints | 25 packages installed, dependency check clean |
| Python regression | SQLite | 73 passed |
| Python regression | PostgreSQL 17.12 test fixture | 73 passed. Dedicated in-memory tests still use SQLite |
| JS state and rendering | Node 24, single-process test runner | 10 passed |
| Browser | Headless Chrome, Playwright, real local MapLibre library | 3 passed. Mobile at 390 × 844 with library failure, desktop filter/search/marker/reset, admin login and stored coordinates |
| Schema cycle | Separate SQLite and PostgreSQL migration databases | Fresh head, check, downgrade to base, 0002 with synthetic rows, head, 0002, head, check. Both clean |
| Duplicate protection | Both migration databases | Original rows remained and duplicate username and type key failed after each revision transition |
| Backup drill | PostgreSQL custom-format dump into a third empty database | Restored 0003 revision and both fixture counts, one admin and one place type |
| Live production configuration and providers | No external service credentials used | Pending |

The Python regression runs used a clean constrained environment. SQLite and PostgreSQL had distinct test data. Browser tests use local assets and mocked API responses for search. No live map coverage, real geocoder response, production backup integrity or real-world performance is implied.

## Release checklist

1. Set `APP_ENV=production`, a stable random application key from a secret store, the intended database URL, HTTPS, `SESSION_COOKIE_SECURE=1` and debug off. Do not copy local development settings into production. Configure a real geocoder contact and update the static asset version.
2. Verify provider plan, attribution, origin restrictions, style URL, quota handling and geocoder policy. On staging, check actual tile loading, GPS denial, Pakistan area lookup, manual pin selection, 2D and optional 3D, and a synthetic admin edit. Confirm that errors are recoverable.
3. Confirm source environment, current revision and destination independently. Take an encrypted backup, restore into a separate clean target and compare revision, row counts, key constraints and representative listings. Record recovery time.
4. Rehearse upgrade on a staging copy. Use the normal online migration path so schema checks execute. Stop and inspect unexpected indexes or missing constraints. Check schema parity and public/admin smoke tests after upgrade.
5. Validate logs, error alerts, backup schedule and deployment-specific dependencies. Set release approval only after reviewing staging evidence.

## Rollback

For a verified 0003 database, coordinate a maintenance window, take a backup and target revision `0002_geocoder_tables` with Flask-Migrate downgrade. This recreates two ordinary indexes while unique constraints stay in place. Restore the matching application build, keep a valid production secret, verify counts, login and public search. The old build may again report the historical index drift. Never use downgrade to base on a database containing real records.

If the schema is inconsistent or a migration stops partway, suspend writes, inspect both tables and restore the verified backup into a separate database before switching traffic. Do not mark a failed migration as applied.

## Next decision

Review the pending staging checks before release. Phase 7 map/list and discovery changes remain separate work.
