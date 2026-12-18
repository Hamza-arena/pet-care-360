"""Single scheduling authority per branch. All local capacity changes share a transaction."""
from datetime import datetime, timezone
import re
from uuid import uuid4

from ..extensions import db
from ..models import (
    Appointment, AppointmentHistory, BookingPolicy, BookingSlot, BranchAvailability,
    Place, Suspension, utcnow,
)
from .availability import local_zone
from .clinic import connected_slots, reconcile, valid_start
from .metrics import booking_metric
from .places import public_places
from .reviews import can_edit, conflicting_reviewer


MODES = {"contact": "Contact only", "external": "External link",
         "internal": "Internal booking", "connected": "Connected clinic"}


class Conflict(ValueError):
    pass


def now():
    return int(utcnow().timestamp())


def branch_zone(place_id):
    schedule = db.session.get(BranchAvailability, place_id)
    return schedule.zone if schedule else "Asia/Karachi"


def parse_local(value, zone):
    try:
        wall = datetime.strptime(value, "%Y-%m-%dT%H:%M")
        local = wall.replace(tzinfo=local_zone(zone))
        if local.utcoffset() != local.replace(fold=1).utcoffset():
            raise ValueError
        return int(local.astimezone(timezone.utc).timestamp())
    except (ValueError, OverflowError, OSError) as exc:
        raise Conflict("Choose a valid, unambiguous local time.") from exc


def mode_for(place):
    policy = db.session.get(BookingPolicy, place.id)
    return policy.mode if policy else ("external" if place.booking_url else "contact")


def bookable(place, mode):
    if mode is None:
        return bool(place.bookable)
    return mode in ("internal", "connected") or bool(mode == "external" and place.booking_url)


def visible(place_id):
    return public_places(require_pin=False).filter(Place.id == place_id).first() is not None


def lock_policy(place_id, mode):
    # A write acquires the branch row on PostgreSQL and the writer lock on SQLite.
    locked = BookingPolicy.query.filter_by(place_id=place_id, mode=mode).update(
        {"mode": BookingPolicy.mode}, synchronize_session=False,
    )
    if locked != 1:
        raise Conflict("Booking settings have changed. Refresh the page.")


def set_mode(place, mode):
    if mode not in MODES or (mode == "external" and not place.booking_url):
        raise Conflict("Choose a booking mode. External booking needs an HTTPS URL on the profile.")
    policy = db.session.get(BookingPolicy, place.id)
    if policy:
        lock_policy(place.id, policy.mode)
        if mode != policy.mode:
            if Appointment.query.filter_by(place_id=place.id).filter(
                Appointment.state.in_(("confirmed", "pending"))
            ).first():
                raise Conflict("Resolve all active appointments before changing the booking mode.")
            BookingSlot.query.filter_by(place_id=place.id, reserved=0).delete()
            policy.mode = mode
    else:
        db.session.add(BookingPolicy(place_id=place.id, mode=mode))


def edit_slot(place_id, start, capacity):
    lock_policy(place_id, "internal")
    if not valid_start(start) or start <= now() or type(capacity) is not int or not 0 <= capacity <= 50:
        raise Conflict("Choose a future time and a capacity between 1 and 50.")
    slot = db.session.get(BookingSlot, (place_id, start))
    if slot and slot.reserved > capacity:
        raise Conflict("This time already has reservations.")
    if slot and not capacity:
        db.session.delete(slot)
    elif slot:
        slot.capacity = capacity
    elif capacity:
        db.session.add(BookingSlot(place_id=place_id, starts_at=start, capacity=capacity))


def choices(place_id, mode):
    if mode == "connected":
        return connected_slots(place_id)
    if mode != "internal":
        return []
    rows = BookingSlot.query.filter(
        BookingSlot.place_id == place_id, BookingSlot.starts_at > now(),
        BookingSlot.reserved < BookingSlot.capacity,
    ).order_by(BookingSlot.starts_at)
    return [row.starts_at for row in rows]


def adjust(place_id, start, delta):
    slots = BookingSlot.query.filter_by(place_id=place_id, starts_at=start)
    guard = BookingSlot.reserved < BookingSlot.capacity if delta > 0 else BookingSlot.reserved > 0
    if slots.filter(guard).update({"reserved": BookingSlot.reserved + delta}, synchronize_session=False) != 1:
        raise Conflict("That slot is no longer available. Choose a different time.")


def record(row, actor, action, start, key=None):
    db.session.add(AppointmentHistory(
        appointment_id=row.id, actor=actor, action=action, starts_at=start,
        state=row.state, request_key=key,
    ))


def replay(key, actor, action, place_id, reference, start):
    entry = AppointmentHistory.query.filter_by(request_key=key).first()
    if not entry:
        return None
    row = db.session.get(Appointment, entry.appointment_id)
    if (entry.actor != actor or entry.action != action or row.place_id != place_id
            or (reference and row.id != reference)
            or (action in ("book", "reschedule") and start != entry.starts_at)):
        raise Conflict("Request key already used for a different action.")
    return row.id


def submit(place_id, owner_id, key, action, *, start=None, reference=None, revision=None, team=False, admin=None):
    """Commit intent and capacity together, then attempt connected delivery."""
    if not re.fullmatch("[0-9a-f]{32}", key or ""):
        raise Conflict("Refresh this form and try again.")
    actor = f"admin:{admin.id}" if admin else f"{'team' if team else 'owner'}:{owner_id}"
    if team and not admin and (not can_edit(place_id, owner_id) or db.session.get(Suspension, place_id)):
        raise Conflict("Branch access is unavailable.")
    if (action == "book") != (reference is None) or action not in (
        ("cancel", "completed", "no_show") if team else ("book", "reschedule", "cancel")
    ):
        raise Conflict("Invalid appointment action.")
    prior = replay(key, actor, action, place_id, reference, start)
    if prior:
        return prior
    place = db.session.get(Place, place_id)
    mode = mode_for(place) if place else None
    if mode not in ("internal", "connected"):
        raise Conflict("This location uses a different booking method.")
    if admin and (not team or not admin.is_active or conflicting_reviewer(admin, place=place)):
        raise Conflict("Administrator access is unavailable.")
    reserving = action in ("book", "reschedule")
    if reserving:
        if not valid_start(start) or start <= now() or not visible(place_id):
            raise Conflict("This location or time is unavailable.")
        if mode == "connected":
            db.session.commit()
            if start not in (connected_slots(place_id) or ()):
                raise Conflict("Clinic availability changed or is offline. Refresh and try again.")
    lock_policy(place_id, mode)
    prior = replay(key, actor, action, place_id, reference, start)
    if prior:
        db.session.rollback()
        return prior
    if reserving and (start <= now() or not visible(place_id)):
        raise Conflict("This location or time is unavailable.")
    if team and (mode != "internal" or (not admin and not can_edit(place_id, owner_id))):
        raise Conflict("Only the responsible team can manage this appointment.")
    if action == "book":
        row = Appointment(id=uuid4().hex, owner_id=owner_id, place_id=place_id, mode=mode,
                          starts_at=start, state="pending", request_key=key)
    else:
        query = Appointment.query.filter_by(id=reference, place_id=place_id, mode=mode)
        if not team:
            query = query.filter_by(owner_id=owner_id)
        row = query.populate_existing().with_for_update().first()
        if not row or row.revision != revision or row.state != "confirmed":
            raise Conflict("Appointment changed. Review its latest status.")
        if (action in ("completed", "no_show")) != (row.starts_at <= now()):
            raise Conflict("This action is unavailable at the current time.")
        row.revision += 1
        row.request_key = key
    if reserving:
        duplicate = Appointment.query.filter(
            Appointment.place_id == place_id, Appointment.owner_id == owner_id,
            Appointment.state.in_(("pending", "confirmed")),
            db.or_(Appointment.starts_at == start, Appointment.target_start == start),
        ).first()
        if duplicate:
            raise Conflict("You already have an active request for this time.")
    if action == "book":
        db.session.add(row)
        db.session.flush()
        record(row, actor, "requested", start)
    if mode == "connected":
        row.state, row.pending_action, row.target_start = "pending", action, start if reserving else None
    else:
        if reserving:
            adjust(place_id, start, 1)
        if action in ("cancel", "reschedule"):
            adjust(place_id, row.starts_at, -1)
        if reserving:
            row.starts_at = start
        row.state = {"cancel": "cancelled", "completed": "completed", "no_show": "no_show"}.get(action, "confirmed")
    record(row, actor, action, row.target_start or row.starts_at, key)
    if action == "book":
        booking_metric(row.id, place_id, "request")
        if row.state == "confirmed":
            booking_metric(row.id, place_id, "confirmation")
    result = row.id
    db.session.commit()
    if mode == "connected":
        reconcile(result)
    return result
