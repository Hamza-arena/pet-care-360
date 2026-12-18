# Phase 9 | Pet owner accounts and favorites

18 December 2026 · [Architecture and roadmap](PETCARE_360_ARCHITECTURE.md) · [Phase 8](PHASE_8_REPORT.md)

## User journey

Guests can search and contact a branch directly. On a place page, **Sign in to save** returns the visitor to that branch after login or registration. A separate **Save place** action records the favorite. **My account** opens the private dashboard.

| Screen | Action |
|---|---|
| `/account/register` | Create a username and password. Registration signs the owner in. |
| `/account/login` | Sign in to a personal account. |
| `/account` | Review pets and saved branches, set map defaults and sign out. |
| `/account/pets/new` | Add a pet name, animal type and optional breed. |
| `/account/pets/<id>/edit` | Edit or remove an owned pet. |
| `/places/<id>` | Save or remove an eligible public branch. |
| `/find-care` | Use saved radius and list/map defaults. Explicit URL choices take precedence. |

A pet's **Find care** shortcut appears when its animal type matches an existing species label, ignoring case. The map receives the public species key. Free-text animal names are supported even before administrators configure all species. No pet names or profile IDs are passed to discovery.

## Data and access boundaries

- `pet_owners` stores normalized usernames, password hashes, account status and the default radius and view. There is no email, phone, home address or GPS column.
- `owner_sessions` stores a digest of a random token and an absolute expiry. Each successful sign-in rotates the browser session. Sign-out and admin sign-in revoke the current owner session. Expired sessions are rejected and cleaned up. The default lifetime is 12 hours.
- `pet_profiles` stores the owner ID, name, animal and optional breed. Reads, edits and deletes are scoped to the authenticated owner. Other owners get a 404. No clinical record fields are provided.
- `favorites` has a composite owner/branch key. Repeated saves are idempotent. Saved places are rechecked against current visibility. Unavailable places have no exposed details and can be removed together.
- Form writes require CSRF protection. Private HTML responses use no-store. Public search parameters remain subject to the existing browser history and access-log policies. Preferences do not persist coordinates.
- A pet owner is a personal identity only. Admin users remain a separate identity class. Matching usernames or numeric IDs confer no additional access. Future business permissions must be granted through an explicit, reviewed business or branch membership and checked server-side. Phase 9 creates no provider permissions.

## Implementation

| Area | Files |
|---|---|
| Models and schema | `app/models.py`, `migrations/versions/0005_pet_owner_accounts.py` |
| Authentication and ownership | `app/owners.py`, `app/auth.py`, `app/forms.py`, `app/config.py`, `app/__init__.py` |
| Dashboard and discovery | `app/templates/owners/`, `app/templates/base.html`, public templates, `app/public.py`, `petcare.css`, `find_care.js`, `find_care_state.js` |
| Regression tests | `tests/test_phase9.py`, `tests_js/discovery.test.mjs`, `tests/browser/find_care.spec.mjs` |

## Verification

**Local result — PASS.** The PostgreSQL test fixture used a new disposable database, with a second database for migrations. Explicit in-memory tests retained SQLite. The temporary PostgreSQL server was stopped after the run.

| Suite | Outcome |
|---|---|
| Python regression with SQLite | 99 passed |
| Python regression with PostgreSQL 17 | 99 passed |
| JavaScript unit tests | 15 passed |
| Playwright with headless Chrome | 10 passed |
| Migration and rollback on both databases | Passed with clean schema comparisons |

The migration rehearsal used synthetic data on both SQLite and PostgreSQL. Checks included a fresh schema, an older directory upgrade, a populated owner profile and favorite, downgrade to 0004, re-upgrade and model/schema comparison. Existing place rows and business mappings were compared after the revision transitions.

The browser flow covered registration from a place, a favorite, adding and editing a pet, preferences, a species shortcut, removal and logout at mobile width. The remaining browser scenarios cover guest discovery, admin editing and tablet and desktop behavior. Map styles and external provider responses were local or simulated.

## Rollout and recovery

1. Verify an encrypted backup and restore on a separate target. Confirm the target database and revision. Rehearse the new application and migration before switching traffic.
2. Use the normal online migration path to upgrade to `0005_pet_owner_accounts`. Run the schema check and verify that existing public place counts and business mappings are preserved.
3. Use HTTPS, a stable protected secret and secure cookies. Review rate limiting across processes, retention and account recovery before public onboarding. Login and registration throttling currently use process-local counters. No email verification or password reset service is included.
4. To roll back, pause writes and preserve owner data separately. Downgrade to `0004_business_directory` with the previous build ready. This drops all four owner tables, including pets and favorites. Re-upgrading alone does not recover those rows. Restore user data from a verified backup if required and invalidate old session tokens.

No development or production database was migrated during this phase. No external messages or deployment actions were performed.
