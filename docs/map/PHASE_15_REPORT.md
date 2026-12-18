# Phase 15 · Multilingual search and Lost & Found

18 December 2026 · Standalone PetCare 360 Map

## Search

On `/find-care`, expand **Search by phrase**, preview the meaning, edit the animal, services or area, then apply. The preview replaces the current category, place type, animal and services. Leave the area blank to keep the map location. Pick a recognised area to start a fresh lookup. The normal area box still supports manual entry.

The CSRF-protected guest endpoint `POST /api/interpret` accepts a form field named `query` of up to 120 characters. Responses contain `animal`, `services`, `area`, `ambiguous` and `unsupported`. The app uses the current catalog, normalises Urdu diacritics, Arabic letter variants, case and punctuation, and consumes the longest phrase first. Conflicts clear the affected field. Unrecognised terms produce a warning. No free text goes into the map URL, geocoder, business metrics or application database. The existing geocoder receives only a selected area from this flow.

AI is off by default. Tests inject a local callable using `SEARCH_FILTER_ADAPTER` with `SEARCH_AI_ENABLED=True`. Only entirely unmatched, unambiguous phrases can reach it. Only current catalog identifiers and supported area names can pass validation. Unknown fields, additional prose, duplicate services, business names, status claims and treatment suggestions are rejected. No model or external AI provider is connected.

### Evaluation set

Each row in the first two groups runs against synthetic catalog entries in `tests/test_phase15.py`. This is a small regression set. It does not measure accuracy across Pakistan.

| Input | Expected animal | Required service | Area |
|---|---|---|---|
| Cat consultation in Lahore | cat | exam | Lahore |
| بِلّی کا معائنہ لاہور | cat | exam | Lahore |
| Billi ka muaina Lahor | cat | exam | Lahore |
| dog grooming in Johar Town, Lahore | dog | grooming | Johar Town, Lahore |
| کتے کی گرومنگ جوہر ٹاؤن لاہور | dog | grooming | Johar Town, Lahore |
| kutta baal katwana johar town | dog | grooming | Johar Town, Lahore |
| cat dog Lahore Karachi | choose one | none | choose one |
| catapult treatment or DHA, each queried separately | unknown | none | unknown |
| billi vaccine with no vaccine entry | cat | unsupported | none |

For nearby results, public visibility, suspension, category, type, species, required services at the same branch, and exact radius determine eligibility. Default order stays ascending unrounded distance then branch ID. Optional `sort=hours` orders by scheduled open, unknown, closed, then distance and ID, before pagination. Classification uses one instant and the branch time zone including special dates. Schedules give no guarantee of live capacity. Emergency confirmations, paid status and verification do not affect this order. Viewport stays alphabetical. Emergency discovery keeps its own eligibility, freshness and ranking.

| Synthetic branch | Latitude offset from 31° N, same longitude | Schedule | Distance position | Hours position |
|---|---|---|---|---|
| A | 0 | Closed with expired emergency confirmation | 1 | 4 |
| B | 0.01° | Missing | 2 | 3 |
| C | 0.02° | Open | 3 | 1 |
| D | 0.02° | Open, higher ID | 4 | 2 |
| E | 0 | Open, unpublished | excluded | excluded |

With a one-item page at offset one, hours order must return D. Invalid sort keys fail with HTTP 400.

## Lost & Found

Install the updated requirements including Pillow, migrate to `0011_pet_notices` and restart. The new tables are additive. Existing branch, booking, review and plan records keep their IDs and fields. Set `LOST_FOUND_ENABLED=1` to expose `/lost-found` and its navigation. The default is off. Disabling the switch hides both pages and photos and preserves stored data.

- Guests can filter approved posts by broad area. Public attributes are selected from fixed lists. There are no coordinates, exact addresses, phone fields, usernames or public descriptions. The initial list covers eleven areas. The Urdu input supports right-to-left text. The surrounding UI is in English.
- Owners may have five active notices and submit up to ten in 24 hours. Posts require administrator review. A member report immediately hides the post and photo for review. Admins may restore or close. The same reporter cannot repeatedly hide a restored notice.
- Photo permission is explicit. Only a single still JPEG or PNG up to 2 MB and 8 megapixels is accepted. The server corrects orientation, flattens transparency, resizes to at most 720 pixels per side and saves a fresh JPEG without original metadata or filename. Owners can remove photos. Human review is still required for faces, addresses and visible contact details.
- The private inbox limits access to the two participants. The server chooses the recipient from the notice or a previously received message. A sender can post up to twenty messages per notice, each up to 400 characters. Members can voluntarily type sensitive details. Messages are stored in the database and are not end-to-end encrypted.
- Area alerts are opt-in. First approval creates local delivery records for subscribers in the selected area, excluding the author. Reapproval does not resend. Unsubscribing removes those alerts. No email, text or push is sent.
- Resolution or moderator closure removes photos, messages and mock deliveries and prevents reopening. Notices expire after 30 days. Run `python -m flask --app run purge-notices` regularly on the intended database to delete expired notices, flags and related data. This maintenance command also works with the board disabled. No job was scheduled. Subscriptions remain until removed.

## Verification

**Outcome — PASS for the local Phase 15 scope.**

| Check | Environment | Result |
|---|---|---|
| Initial full Python regression | Isolated SQLite and PostgreSQL 17 | 154 passed on each. One new test on each attempted to read a CSRF field from a moderation form after it had disappeared. All 150 pre-existing tests passed. |
| Final `python -m pytest -q tests/test_phase15.py tests/test_phase11.py` | Both databases | 18 passed on each, including the corrected replay of a previously issued CSRF token against a resolved notice and a new transparent-pixel test. The full Python suite was not repeated after these changes. |
| Alembic upgrade, downgrade, re-upgrade, schema check | Both databases | Passed. A populated revision 0010 fixture retained places, business links, pet owners, booking policy, appointments and reviews through the cycle. |
| `node --test --test-isolation=none tests_js/*.test.mjs` | Local Node | 16 passed |
| `python -m scripts.verify_browser` | Chrome, synthetic localhost app, mocked providers | 19 passed. Urdu input direction, ambiguous phrases, editing before geocoding, hours sorting at 1280 and 360 pixels, mobile notice submission, desktop moderation and resolution were covered. |
| Static checks | Local workspace | Python compilation, 48 Jinja templates, JavaScript syntax, new-file whitespace and `git diff --check` passed. |

## Files and compatibility

- Discovery changes are in `app/api.py`, `app/public.py`, `app/services/discovery.py`, `app/services/places.py`, `app/templates/public/find_care.html`, `app/static/js/find_care.js`, `find_care_state.js` and `phrase_search.js`.
- Community changes are in `app/community.py`, `app/models.py`, `migrations/versions/0011_pet_notices.py`, `app/templates/base.html`, `app/templates/public/community.html` and shared `app/static/css/petcare.css`.
- Integration touches `app/__init__.py`, `app/auth.py`, `app/config.py`, `.env.example` and `requirements.txt`. Test coverage lives in `tests/test_phase15.py`, `tests_js/discovery.test.mjs`, `tests/browser/find_care.spec.mjs` and `scripts/verify_browser.py`. Existing URLs, response shapes, project edits and unrelated UI work are preserved.

## Rollback and release

Disable the board flag and restart for an immediate board shutdown. For a full rollback, stop writes, back up data and restore the previous application and static assets together. The additive tables can remain during application rollback. If a schema rollback is required, first confirm that the five new tables can be discarded, then run `python -m flask --app run db downgrade 0010_business_metrics` against the intended backed-up target. This permanently deletes community notices, photos, messages, abuse flags, subscriptions and alert records.

Local verification covers synthetic data only. No live provider, real credentials, real notification, existing user database, deployment or clinic change was involved. Before a public pilot, review the area list with local speakers, arrange moderator coverage, enforce operational abuse limits and schedule retention cleanup. No external alert transport or live AI integration is included. Phase 16 remains separate.
