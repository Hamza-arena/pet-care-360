# Phase 12 | Appointments and clinic integration

18 December 2026 · [Architecture and roadmap](PETCARE_360_ARCHITECTURE.md) · [Phase 11](PHASE_11_REPORT.md)

## Booking methods

An administrator selects the method in **Places → Bookings**. Each branch has one scheduling authority. Existing branches without a policy keep the previous external link behavior when they have a booking URL. Other branches start with direct contact.

| Method | Owner experience | Authority |
|---|---|---|
| Contact only | Use available contact actions. No appointment is created. | Branch |
| External link | Follow the branch's HTTPS link. No appointment is recorded locally. | External booking provider |
| Internal booking | Sign in, select an offered start and confirm. The map checks capacity at submission. | Map database |
| Connected clinic | Sign in, select a clinic time and submit a request. Pending requests await a matching clinic decision. | Clinic adapter |

A mode change is blocked while a confirmed or pending appointment exists. Switching methods clears unused local times. The original external URL stays on the branch for later reuse. Public HTML and JSON hide it while another method is selected. The existing search response fields are preserved.

## Screens and permissions

| Page | Actions |
|---|---|
| `/admin/places/<id>/bookings` | Set the method, publish internal times and adjust capacity. Support staff with admin access can resolve confirmed internal appointments by reference without seeing owner usernames here. Existing administrator conflict checks apply. |
| `/business/places/<id>/bookings` | Assigned teams can see the branch list and owner usernames. Managers can offer times, change capacity and remove empty slots. Staff and managers can cancel future internal bookings or record completed and no-show outcomes after the start. Suspended branches are blocked. |
| `/places/<id>/book` | A signed-in owner can request a future time at an eligible public branch. |
| `/account/appointments` | The owner's private list includes the recorded state of each appointment. |
| `/account/appointments/<reference>` | Check status and history. Move or cancel a confirmed future appointment. Request a clinic status update when connected. |

Booking forms require CSRF tokens. Appointment pages use `no-store`. Owner lookups are scoped to the signed-in account. The map stores scheduling identifiers, times and state history. The adapter receives no owner name, pet profile, clinical notes, prescriptions or billing fields.

## Internal scheduling rules

- Each slot is a branch and UTC start time. The editor uses the branch time zone from Availability or defaults to `Asia/Karachi`. Ambiguous and nonexistent local times are rejected.
- The initial model offers general appointments with 1–50 places per start. A manager or administrator explicitly offers each staffed time. Opening hours and emergency confirmations never generate slots. Duration, clinician calendars and overlapping service resources are outside this model.
- The first submission records a request and a confirmation in a single transaction. A write to the booking policy serializes competing branch changes. A conditional counter update reserves only when there is remaining capacity. The database constraint keeps reservations between zero and capacity.
- A move reserves the new time and releases the old time in the same transaction. A conflict rolls back both operations. Cancellation releases one place. Attendance outcomes do not reopen a past time.
- Each operation has a unique request key in history. An exact retry returns the original appointment. Reusing a key for another actor, action, target or time fails. A revision check rejects edits from stale pages.
- After the appointment starts, the assigned team or admin support records **Completed** or **No-show** explicitly. A link click, request or confirmation alone never records attendance.

## Clinic adapter contract

The application accepts a per-branch mapping in `CLINIC_ADAPTERS` keyed by integer place ID. Only test environments in this project install adapters. No clinic URL, credential, webhook or live transport has been added.

| Operation | Contract |
|---|---|
| `inventory(place_id)` | Return a timestamped inventory of available UTC starts. The current freshness limit is 60 seconds. Missing, future-dated or stale inventory cannot be booked. Availability is checked again at submission. |
| `lookup(place_id, reference)` | Return the latest authoritative snapshot or no record. Raise a timeout or connection error on outage. |
| `submit(command)` | Accept a branch ID, map appointment reference, unique request key, operation, UTC time and optional external ID. Repeating a key must return the same logical operation. The clinic owns allocation and capacity. |

The local transaction commits the pending command before calling the adapter. A timeout leaves the request pending. The clinic can confirm, decline or expire a new request. A cancellation or rescheduling request also remains pending until the clinic reports its outcome. The previous time stays visible while the change is pending. A declined change to an existing confirmed appointment must return the still-confirmed original time as a full snapshot. The owner can make another change after the outstanding operation resolves.

Snapshots carry the branch, reference, request key, stable external appointment ID, branch-unique event ID, increasing version, current state and effective UTC start. The service checks correlation, rejects mismatches and older versions, and applies the event and history together. Duplicate event IDs cannot create a second transition. Terminal states cannot be reopened by late updates.

**Reconciliation** runs from **Check clinic status** or `python -m flask --app run reconcile-appointments`. The command checks active connected rows, polls before retrying a missing request and retains the original request key. Confirmed rows are polled for later clinic changes. A missing response cannot confirm a visit. The command is available for an operator to run. No automatic schedule was installed.

Before live use, agree on authentication, branch identity, timeout limits, request deduplication, snapshot semantics and a reconciliation schedule with the clinic. The production adapter must authenticate data and enforce timeouts. No credentials or private medical database access were required for these tests.

## Files and compatibility

- Data and migration — `app/models.py` and `migrations/versions/0008_appointments.py` add `booking_policies`, `booking_slots`, `appointments` and `appointment_history`.
- Application — `app/bookings.py`, `app/services/booking.py`, `app/services/clinic.py`, `app/__init__.py`, `app/cli.py`, `app/public.py` and `app/api.py`.
- Interface — `app/templates/bookings/`, the admin places list and form, the owner and business dashboards, public place details and `app/static/css/petcare.css`.
- Verification and documentation — `tests/test_phase12.py`, `tests/browser/find_care.spec.mjs`, `scripts/verify_browser.py`, README, the roadmap and this report. Earlier workspace edits were preserved. The separate clinic application and the project database were left untouched.

## Verification

**Outcome — PASS for local acceptance.** The live clinic connection and deployment remain unverified. The project scope specified test doubles only.

| Check | Environment and result |
|---|---|
| `python -m pytest -q --tb=short -p no:cacheprovider` | 129 passed on disposable SQLite and 129 passed on isolated PostgreSQL 17. The temporary PostgreSQL server was stopped. |
| `python -m scripts.verify_browser` | 15 passed with headless Chrome and an in-memory Flask application. Desktop setup, 360 px owner booking, rescheduling, cancellation and a delayed clinic confirmation were exercised using synthetic data. |
| `node --test --test-isolation=none tests_js/*.test.mjs` | 15 passed |
| Database cycle | SQLite and isolated PostgreSQL 17. Clean upgrade, schema check, downgrade to base, seeded upgrade from 0007, downgrade to 0007 and re-upgrade passed. Place data including the external URL and original hours, business links and account rows matched. |
| Static checks | Python compilation, 37 Jinja templates and `git diff --check` passed. |

The concurrency tests started two client requests together using a barrier and separate database sessions. Only one of two owners competing for the last seat succeeded. Replaying the same request concurrently returned one appointment to both attempts. Moving into a full time left the original reservation in place. Duplicate cancellation released capacity once. Stale revisions and unauthorized actions were rejected.

The clinic double simulated stale inventory, a timeout after acceptance, an unavailable connection, a missing response, a delayed decision, duplicate IDs and out-of-order versions. A pending request stayed pending until the matching clinic response was retrieved. The initial regression run caught a change to the admin form's HTTPS help text. The original wording was restored and the existing assertion was kept.

## Rollout and rollback

1. Back up the target and verify restoration on a separate copy. Rehearse `python -m flask --app run db upgrade 0008_appointments` and `python -m flask --app run db check`. Check legacy links, confirm branch time zones and assign staff before offering local slots.
2. For rollback, pause new bookings and retry jobs, reconcile pending connected requests and arrange continuity for all open visits. Archive the four new tables securely. Downgrading the map does not cancel appointments in any clinic.
3. Rehearse `python -m flask --app run db downgrade 0007_branch_availability` with the Phase 12 migration present. This removes booking methods, internal slots, local appointments, pending commands and history. Restore the matching Phase 11 application and verify the original external URLs before reopening. A stored external URL hidden by a policy can reappear after downgrade.

Phase 13 remains separate.
