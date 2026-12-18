# Phase 8 | Businesses, branches and service discovery

18 December 2026 · [Architecture](PETCARE_360_ARCHITECTURE.md) · [Phase 7](PHASE_7_REPORT.md)

## What changed

A business represents a brand. Each existing place is a physical branch. The branch keeps its current public ID, URL, name, contacts, hours, pin, booking link and visibility. Branches may share a business without sharing services or contact details.

| Area | Implementation |
|---|---|
| Data | `app/models.py`, `migrations/versions/0004_business_directory.py` |
| Business and review workflows | `app/admin.py`, `app/forms.py`, `app/services/directory.py`, `app/cli.py`, admin templates and base navigation |
| Public discovery | `app/services/places.py`, `app/api.py`, `app/public.py`, public templates, `find_care.js`, `find_care_state.js`, `petcare.css` |
| Tests | `tests/test_phase8.py`, `tests_js/discovery.test.mjs`, `tests/browser/find_care.spec.mjs`, `scripts/verify_browser.py` |

## Admin workflow

1. Open **Admin → Directory**. Create a category, services and animals. Keys are stable lowercase identifiers. Labels are public.
2. Open **Place types**. Assign an existing type to a category or leave it uncategorized. The hierarchy is two levels. Hiding a parent excludes its types and locations from public search and detail pages until restored.
3. Register a new branch or edit a listing. Pick an existing business or create a separate one. A blank new business name defaults to the branch name. A business rename leaves its branch names intact. Reassigning a sole branch leaves the old business available for reuse.
4. Check supported animals for each service on the branch form. The admin can clear offerings explicitly. Older form submissions without directory fields preserve existing business and service assignments.
5. Review similar active listings on the directory page. The review list shows up to 50 pairs, based on matching phone digits, normalized name and city, or the same four-decimal coordinate cell. These heuristics can miss duplicates or flag genuine branches. No automatic merge or deletion takes place. Correct the assignment, deactivate an actual duplicate or mark the pair as distinct. Dismissals are stored by place ID pair.

## Public behavior

The category and animal selectors and service checkboxes use the configured directory. Empty groups are omitted. Existing public response fields stay unchanged. Both nearby and viewport endpoints accept optional `category`, `species` and repeated `service` keys. For example, `species=cat&service=exam&service=lab` requires the same branch to offer both services for cats. With no species selected, each service can match any animal. The API accepts at most 12 distinct services per search.

A branch profile lists its supported animals under each service and links to other active public branches of the same business. Private or hidden branches are excluded. Unpinned public branches retain their detail pages and have no directions link. They are excluded from geographic search. The new examples exist only in isolated test fixtures.

## Data rollout and recovery

- The required revision is `0004_business_directory`, following `0003_remove_redundant_indexes`. No real project database was migrated in this work.
- Back up the target and verify restoration on a separate copy. Pause listing changes while upgrading. Use an online connection with `python -m flask --app run db upgrade`. The migration creates additional tables without rewriting the old place or type tables.
- Every unmapped existing place receives an independent business, including private, inactive and missing-pin rows. The backfill checks counts. The bridge has a unique place primary key. Never merge by name alone.
- Run `python -m flask --app run db check`. Confirm total places equal linked rows and spot-check representative IDs, branch-specific data, types and visibility. The optional `backfill-businesses` command repairs new unmapped imports. Repeat runs should report zero creations. A count mismatch aborts the repair before commit.
- For rollback, preserve a full backup including the new tables. Rehearse `python -m flask --app run db downgrade 0003_remove_redundant_indexes` on a clone and restore the matching Phase 7 application assets. Downgrading keeps legacy place records but drops business assignments, parent categories, services, species, offerings and review dismissals. Hidden category restrictions also disappear. Preserve required listing restrictions before restoring public traffic. A later upgrade alone cannot reconstruct manually curated data.
- The migration and CLI target a single writer. The initial admin directory loads the registry in memory. Profile and paginate it before large-scale imports.

## Validation

**Local result — PASS.** The full regression suites used isolated test targets. Tests that explicitly use in-memory SQLite kept that configuration in both Python runs.

| Check | Outcome |
|---|---|
| Python regression, SQLite | 93 passed |
| Python regression, PostgreSQL 17 fixture | 93 passed |
| JavaScript state and rendering | 14 passed |
| Playwright in headless Chrome | 9 passed |
| SQLite upgrade from 0003, rollback and repeat | Legacy rows and independent business assignments verified |
| Separate PostgreSQL migration database | Clean schema checks on fresh and upgraded head, downgrade to base, 0003 data upgrade, rollback to 0003 and repeat, preserved place rows and working business ID sequence |
| Backfill repair | Two missing links created on first run, zero on repeat |

The temporary PostgreSQL cluster was shut down after verification.

The tests cover equal names, missing coordinates, multiple branches, transfer, protected admin access, catalog validation, rejected offering IDs, inactive categories, private siblings, multi-service and species filtering, repeat backfill, migration reconciliation, coordinated URL state and browser journeys.

Browser checks used disposable SQLite records and real local MapLibre with a synthetic style. They do not verify live provider access, production data, or a physical mobile device. No deployment or production seeding was performed.
