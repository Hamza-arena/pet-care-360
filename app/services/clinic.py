"""Trusted, branch-scoped adapter boundary. No network transport is installed."""
from dataclasses import dataclass
from typing import Protocol

from flask import current_app
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models import Appointment, AppointmentHistory, utcnow
from .metrics import booking_metric


@dataclass(frozen=True)
class Inventory:
    checked_at: int
    starts: tuple[int, ...]


@dataclass(frozen=True)
class Command:
    place_id: int
    reference: str
    request_key: str
    action: str
    starts_at: int
    external_id: str | None


@dataclass(frozen=True)
class Snapshot:
    place_id: int
    reference: str
    request_key: str
    external_id: str
    event_id: str
    version: int
    state: str
    starts_at: int


class ClinicAdapter(Protocol):
    """Implementations authenticate responses and enforce a bounded timeout."""

    def inventory(self, place_id: int) -> Inventory: ...
    def lookup(self, place_id: int, reference: str) -> Snapshot | None: ...
    def submit(self, command: Command) -> Snapshot | None: ...


TERMINAL = {"declined", "expired", "cancelled", "completed", "no_show"}


def adapter(place_id):
    return current_app.config.get("CLINIC_ADAPTERS", {}).get(place_id)


def valid_start(value):
    return type(value) is int and 0 < value < 253402214400


def connected_slots(place_id):
    client = adapter(place_id)
    if not client:
        return None
    try:
        result = client.inventory(place_id)
    except OSError:
        return None
    now = int(utcnow().timestamp())
    if (not isinstance(result, Inventory) or not isinstance(result.starts, tuple)
            or type(result.checked_at) is not int
            or not 0 <= now - result.checked_at <= 60):
        return None
    return sorted({start for start in result.starts if valid_start(start) and start > now})


def apply_snapshot(command, update):
    """Apply only authenticated full snapshots obtained by the configured adapter."""
    if (not isinstance(update, Snapshot)
            or (update.place_id, update.reference, update.request_key) !=
               (command.place_id, command.reference, command.request_key)
            or not all(isinstance(v, str) and 0 < len(v) <= 100 for v in (update.external_id, update.event_id))
            or type(update.version) is not int or not 0 < update.version < 2**63
            or not valid_start(update.starts_at)
            or not isinstance(update.state, str) or update.state not in TERMINAL | {"pending", "confirmed"}):
        return False
    key = f"{command.place_id}:{update.event_id}"
    # Compare-and-swap protects against overlapping polling and delivery attempts.
    query = Appointment.query.filter(
        Appointment.id == command.reference, Appointment.place_id == command.place_id,
        Appointment.mode == "connected", Appointment.request_key == command.request_key,
        Appointment.clinic_version < update.version,
        Appointment.state.in_(("pending", "confirmed")),
        db.or_(Appointment.external_id.is_(None), Appointment.external_id == update.external_id),
    )
    if update.state == "pending":
        query = query.filter(Appointment.pending_action.isnot(None))
    fields = dict(state=update.state, external_id=update.external_id, clinic_version=update.version,
                  revision=Appointment.revision + 1)
    if update.state != "pending":
        fields.update(starts_at=update.starts_at, pending_action=None, target_start=None)
    try:
        if query.update(fields, synchronize_session=False) != 1:
            db.session.rollback()
            return False
        if update.state == "confirmed":
            booking_metric(command.reference, command.place_id, "confirmation")
        db.session.add(AppointmentHistory(
            appointment_id=command.reference, event_key=key, actor="clinic", action="clinic_update",
            state=update.state, starts_at=update.starts_at,
        ))
        db.session.commit()
        return True
    except IntegrityError:
        db.session.rollback()
        return False


def reconcile(reference):
    row = db.session.get(Appointment, reference)
    if not row or row.mode != "connected" or row.state in TERMINAL:
        return False
    client = adapter(row.place_id)
    if not client:
        return False
    command = Command(row.place_id, row.id, row.request_key, row.pending_action or "lookup",
                      row.target_start or row.starts_at,
                      None if row.pending_action == "book" else row.external_id)
    # Do not hold a database transaction while waiting for another system.
    db.session.commit()
    try:
        update = client.lookup(command.place_id, command.reference)
        if update is not None:
            if (not isinstance(update, Snapshot) or update.place_id != command.place_id
                    or update.reference != command.reference):
                return False
            if update.request_key == command.request_key:
                return apply_snapshot(command, update)
        if command.action == "lookup":
            return False
        # Missing request or previous command still visible. Retry the same key.
        return apply_snapshot(command, client.submit(command))
    except OSError:
        return False
