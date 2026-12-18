# Phase 13 | Visit reviews and reputation

18 December 2026 · [Architecture and prompts](PETCARE_360_ARCHITECTURE.md) · [Phase 12](PHASE_12_REPORT.md)

## Eligibility and publication

An owner can review one of their own completed internal or connected appointments after its scheduled start. The branch must still be public and active. The database enforces one review per appointment and a rating from 1 through 5. A second completed visit can have its own review. Calls, external clicks, pending requests, confirmations, cancellations and no-shows cannot establish eligibility.

Current staff, managers and business owners cannot review their own branch. Assigning one of these roles excludes that person's existing reviews from that branch's public list and rating while the role is held. An account that used a team role to record its own completion cannot submit a review after leaving the team. The equivalent admin check uses normalized usernames across the two account directories.

| Page | Who can use it and what they can do |
|---|---|
| `/places/<id>` | Guests can read ratings, reviews and branch responses. Signed-in owners can report a review or reply. |
| `/account/appointments/<reference>/review` | The appointment owner can create or edit their review, inspect decisions and appeal a hidden review. |
| `/account/reviews` | An owner can find their reviews, including hidden ones. |
| `/business/places/<id>/feedback` | A branch manager or the owning business account can post and edit the branch's response to a visible review. Ordinary staff have no reply permission. |
| `/admin/feedback` | Administrators can inspect pending reports and appeals, or browse the full review history. Branch registration and document checks remain at `/admin/reviews`. |

## Rating rules and privacy

- A new review is public immediately. The public average is the arithmetic mean of eligible, visible ratings for that branch, displayed to one decimal place. The sample size counts completed visits that have reviews. It can include separate visits by the same account.
- The **Limited feedback** label appears for one through four reviews. Five is a display choice for the pilot. Zero reviews shows an empty state and a null average. A small sample cannot establish quality on its own.
- A shared database query computes both the rating and the list when the page is read. Edits, moderation decisions and role changes apply on the next read. The branch score has no effect on emergency order.
- `GET /api/places/<id>/reviews?page=1` returns the count, average, limited flag, page, more flag and up to ten reviews. Entries contain only a review identifier, rating, text and visible branch response. Hidden and suspended branches are unavailable. Existing map and place JSON shapes are preserved.
- Public reviews and the branch reply page omit usernames, appointment references, visit timestamps and private case history. Review identifiers are generated independently of appointment references. Text is escaped. Free text can still identify someone, so the forms ask users to omit names, contact information and medical details. There is no automated redaction.
- The application checks known accounts and memberships. It cannot reliably identify a person operating under unrelated usernames. Independent identity verification and real-world moderation procedures remain operational work.

## Reports, decisions and appeals

Signed-in visitors can send a private report. Each account can report once while the same case is open. Reporting leaves the score unchanged. An administrator can dismiss reports, hide or restore a review, or hide or restore just the response. Each decision requires a reason. An administrator associated with the branch or matching the author's normalized username cannot decide the case.

Hiding a review removes it and its reply from public results and recalculates the score. Hiding only the response keeps the rating. An author can edit a hidden review without making it public again. They can appeal once per hiding decision. Restoration accepts a pending appeal. A denial keeps the review hidden. The author's history includes their previous text, ratings, visibility decisions and appeal history. Private reports stay in the moderation log.

Each change writes an event with its revision and actor in the same transaction. A database uniqueness constraint and revision checks guard against duplicate reviews and stale edits. The history uses ordinary database tables, so database and backup access still need controls.

## Changed files

- Models and schema — `app/models.py` and `migrations/versions/0009_visit_reviews.py` add `visit_reviews` and `visit_review_events`.
- Application — `app/reputation.py`, `app/services/reputation.py`, `app/__init__.py`, `app/bookings.py` and `app/public.py`.
- Interface — `app/templates/reputation/`, the shared navigation, appointment details, personal and business dashboards, public place details and `app/static/css/petcare.css`.
- Tests and guidance — `tests/test_phase13.py`, `tests/browser/find_care.spec.mjs`, `scripts/verify_browser.py`, README, the architecture playbook and this report. Earlier workspace changes were preserved.

## Verification

**Outcome — PASS for local acceptance.** The full suites ran on disposable databases. The final branch response navigation was also checked in the focused SQLite and Chrome runs.

| Check | Environment and result |
|---|---|
| `python -m pytest -q --tb=short -p no:cacheprovider` | 141 passed on SQLite and 141 passed on PostgreSQL 17. The isolated PostgreSQL server stopped after the run. |
| Focused Python checks | 19 passed on disposable SQLite across `tests/test_phase13.py` and `tests/test_phase4.py`. Covered eligibility, duplicate review attempts, branch boundaries, staff conflicts, editing, hidden content, appeals, pagination, low sample labels and rating recalculation. |
| Concurrent writes | A separate SQLite check used two independent sessions synchronized before saving. Duplicate creation and concurrent edits each produced one save and one conflict. The final review matched the second of two history entries. |
| `python -m scripts.verify_browser` | 16 passed with synthetic data in headless Chrome. The 360 px owner flow covered publication, appeal and a business reply. Desktop moderation at 1280 px hid and restored the review. The score disappeared and returned as expected. Usernames and appeal text stayed out of public feedback. |
| `node --test --test-isolation=none tests_js/*.test.mjs` | 15 passed |
| Migration and rollback | Clean upgrades, schema drift checks, downgrade to base, seeded upgrade from 0008, rollback to 0008 and re-upgrade passed on SQLite and PostgreSQL 17. The sample place, business mapping, personal account, booking policy and completed appointment matched. Downgrading removed the sample review. |
| Static checks | Python compilation, 45 Jinja templates and `git diff --check` passed. |

## Rollout and rollback

Back up the target and rehearse on a restored copy. Run `python -m flask --app run db upgrade 0009_visit_reviews` and `python -m flask --app run db check`. Existing appointments keep their identifiers and states. No reviews or ratings are seeded by the migration.

For rollback, pause review and moderation writes. Archive both new tables securely, including pending reports, appeals, replies and previous versions. Rehearse `python -m flask --app run db downgrade 0008_appointments` with the migration available, then restore the matching Phase 12 code. The downgrade deletes all review data and history. It preserves bookings and previous branch settings.

The project database and separate clinic application were left unchanged. Live clinic integration, real patient records and deployment were outside the test scope. Phase 14 remains separate.
