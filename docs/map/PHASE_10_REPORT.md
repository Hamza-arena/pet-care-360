# Phase 10 | Business portal and moderation

18 December 2026 · [Architecture and prompts](PETCARE_360_ARCHITECTURE.md) · [Phase 9](PHASE_9_REPORT.md)

**Outcome — PASS for the local workflow.** The portal now accepts registrations, claims and corrections. Administrators can review private evidence, manage publication and respond to public reports. The existing project database was left unchanged. No deployment, external service calls or real documents were used.

## Who can do what

| Person | Entry point | Access |
|---|---|---|
| Visitor | Public place details | Report incorrect information without signing in. |
| Personal account holder | My account → Business portal | Register a business and first branch, claim an existing public branch or revise a returned submission. Only the applicant can revise it. |
| Business owner | My businesses → Add branch | Submit a new location under that business. Registration approval grants ownership and management of the first branch. |
| Branch manager | My branches → Staff access | Add or remove an active account by username. An approved claim grants control of that location alone. |
| Manager or staff member | My branches → Propose changes | Submit location, contact, hours, booking, service and animal changes for an assigned branch. |
| Administrator | Reviews → Pending reviews or Decision history | Compare submissions, download private evidence and record a decision. Review reports separately. |
| Administrator | Places → Publication | Publish, unpublish, suspend or restore a branch with a reason. |

## What a decision changes

1. The applicant sends a proposal, a note and a redacted document. A pending request keeps a snapshot of the existing branch. The live listing stays unchanged while review is open.
2. A branch can have one pending claim or edit. New locations use a normalized name and coordinates rounded to four decimal places to flag duplicates. Nearby locations with different names still need human review.
3. The reviewer opens the document, confirms that they reviewed it and have no personal interest, and provides a decision reason. The system checks for that administrator's access event on this request before accepting approval. Applicants can see the reason, so keep confidential details out of it.
4. A request for changes allows one linked resubmission with fresh evidence. Previous decisions stay in history. A conditional update prevents a second reviewer from deciding an already closed request. Approval checks the latest branch state, applicant access and suspension. A stale proposal must be corrected or rejected.
5. Approved new locations start private. Existing claims preserve publication settings. Managed branch edits cannot change publication through the directory form. Publication requires a pin, active branch and visible category and type. Verification describes the branch claim. Opening hours remain descriptive and carry no live availability guarantee.
6. A public report can be resolved or dismissed. A report alone leaves the listing unchanged. Suspension hides it from search, public HTML and JSON details, related branches and saved listing details. Restoration respects the branch's current visibility settings.

## Evidence handling and release limits

- The application stores evidence in a deferred binary database column. Reviewers download it through a CSRF-protected POST with an application-generated filename, attachment disposition, `nosniff` and `no-store`. Access and decisions are logged. There is no public upload path.
- The file limit is 2 MiB, with 128 KiB extra for the multipart request. PDF, JPEG and PNG checks examine file signatures only. Treat files as untrusted. Before accepting real documents, set up malware screening, controlled storage and backup access, and a retention and deletion policy. There is no automatic evidence purge.
- The owner and admin directories have separate credentials. The conflict check uses matching normalized usernames and related applicant, business, manager and staff roles. Different aliases belonging to one person cannot be reliably detected. Establish verified identity links and an independent reviewer process before real onboarding.
- The upload limit defaults to 20 attempts per account per hour in each application process. Use shared limits across workers before a multi-worker launch. Review events use ordinary database tables and require restricted database access.

## Verification

| Check | Environment | Result |
|---|---|---|
| `python -m pytest -q --tb=short -p no:cacheprovider` | Disposable SQLite | 106 passed |
| Same Python suite | New database on isolated PostgreSQL 17 | 106 passed. The temporary server stopped after testing. |
| `node --test --test-isolation=none tests_js/*.test.mjs` | Local Node | 15 passed |
| `python -m scripts.verify_browser` | Headless Chrome, in-memory Flask app, local MapLibre and mock style | 11 passed. The new flow used a 360 px registration screen and a 1280 px review screen. The detail URL returned 404 after approval and showed the verified listing after publication. |
| Upgrade, schema check, downgrade to base, seeded upgrade from 0005, downgrade to 0005 and re-upgrade | SQLite and PostgreSQL | Schema checks clean. Sample places, business links and personal accounts matched before and after. The sample review was removed by downgrade. |
| Python compilation, Jinja compilation and `git diff --check` | Local workspace | Passed. All 28 templates compiled. |

The seven Phase 10 tests cover duplicate claims, conflicting decisions, reviewer-specific evidence access, self-review, correction ownership, branch boundaries, staff removal, stale edits, service updates, upload restrictions, publication, reports, suspension and audit events. The competing reviewer scenario replays decisions sequentially. Simultaneous load and live map provider behavior remain untested. Live verification was outside this phase.

## Files and compatibility

- Routes and access rules live in `app/providers.py`, `app/services/reviews.py`, `app/admin.py` and `app/__init__.py`. Public discovery and details use `app/services/places.py` and `app/public.py`.
- `app/models.py` and `migrations/versions/0006_provider_reviews.py` add six tables for ownership, managers, staff, suspensions, requests and events. Existing place IDs, public URLs, API fields, admin login and owner accounts remain in place. Existing listings receive no automatic manager.
- UI changes cover `app/templates/providers/`, `base.html`, the admin place form and list, owner dashboard, public place details and `app/static/css/petcare.css`.
- Verification and documentation cover `tests/test_phase10.py`, `tests/browser/find_care.spec.mjs`, the README, architecture playbook and this report. Existing workspace changes were preserved.

## Migration and rollback

1. Back up the database and verify restoration on a separate copy. Rehearse `python -m flask --app run db upgrade 0006_provider_reviews` and `python -m flask --app run db check` there. Confirm existing listings and account access before scheduling a release.
2. For rollback, stop writes and take a fresh protected backup. Record suspended IDs and explicitly unpublish those branches before running older code. The previous version ignores suspensions.
3. Prefer restoring the matched pre-release database and application after accounting for later writes. If retaining later directory data, first archive the six new tables securely. Rehearse `python -m flask --app run db downgrade 0005_pet_owner_accounts` against a copy with the Phase 10 migration available.
4. Downgrade removes memberships, suspensions, evidence, requests and history. It leaves approved businesses, branches and profile changes in the directory. Reconcile those records, restore the previous application and recheck public visibility before accepting traffic.

**Release decision** — Ready for local acceptance with synthetic data. Resolve evidence handling and reviewer identity requirements before collecting real documents. Phase 11 remains separate.
