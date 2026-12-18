from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import uuid4

import pytest

from app.extensions import db
from app.models import (
    Appointment, AppointmentHistory, BookingPolicy, BookingSlot, BranchManager,
    BranchStaff, PetOwner, Suspension,
)
from app.services import booking, clinic
from tests.test_phase1 import login
from tests.test_phase2_geo import add_place
from tests.test_phase9 import owner_client
from tests.test_phase10 import post, csrf_from


def key():
    return uuid4().hex


@pytest.fixture
def branch(app, place_type):
    return add_place(app, place_type, "Oak Veterinary", 31.5, 74.3, bookable=True)


@pytest.fixture
def schedule(app, branch):
    first = (booking.now() // 60 + 1440) * 60
    second = first + 3600
    with app.app_context():
        db.session.add(BookingPolicy(place_id=branch, mode="internal"))
        for start in (first, second):
            db.session.add(BookingSlot(place_id=branch, starts_at=start, capacity=1))
        db.session.commit()
    return first, second


def book(client, branch, start, **data):
    return post(client, f"/places/{branch}/book", start=start, key=data.get("key", key()))


def test_external_and_contact_never_create_appointments(app, branch, place_type, admin):
    guest = app.test_client()
    place = f"/places/{branch}"
    assert 'href="https://example.com/book"' in guest.get(place).text
    assert guest.get(place).json is None
    person = owner_client(app)
    assert book(person, branch, booking.now() + 600).status_code == 404
    other = add_place(app, place_type, "Phone only", 31, 74, booking_url=None)
    assert "Book appointment" not in guest.get(f"/places/{other}").text
    reviewer = app.test_client()
    login(reviewer)
    url = f"/admin/places/{branch}/bookings"
    assert guest.get(url).status_code == 302
    assert post(reviewer, url, action="mode", mode="contact").status_code == 302
    assert "Book appointment" not in guest.get(place).text
    assert guest.get(place, headers={"Accept": "application/json"}).json["booking_url"] is None
    assert post(reviewer, url, action="mode", mode="external").status_code == 302
    assert "Book appointment" in guest.get(place).text
    assert "no appointment requests" in person.get("/account/appointments").text
    with app.app_context():
        assert Appointment.query.count() == 0


def test_internal_retry_reschedule_conflict_and_release(app, branch, schedule, admin):
    first, second = schedule
    owner, other = owner_client(app), owner_client(app, "other")
    form = owner.get(f"/places/{branch}/book")
    assert form.cache_control.no_store and "Confirm appointment" in form.text
    request_key = key()
    first_result = book(owner, branch, first, key=request_key)
    assert first_result.status_code == 302
    path = first_result.location
    assert "Confirmed" in owner.get(path).text
    assert book(owner, branch, first, key=request_key).location == path
    assert book(owner, branch, second, key=request_key).status_code == 409
    assert book(other, branch, first).status_code == 409
    assert other.get(path).status_code == 404
    assert post(other, path, action="cancel", key=key(), revision=1).status_code == 404
    second_path = book(other, branch, second).location
    assert post(owner, path, action="reschedule", key=key(), revision=1, start=second).status_code == 409
    with app.app_context():
        assert db.session.get(BookingSlot, (branch, first)).reserved == 1
        assert db.session.get(Appointment, path.split("/")[-1]).starts_at == first
    reviewer = app.test_client()
    login(reviewer)
    url = f"/admin/places/{branch}/bookings"
    assert post(reviewer, url, action="mode", mode="contact").status_code == 409
    assert post(reviewer, url, action="remove", start=first).status_code == 409
    assert post(other, second_path, action="cancel", key=key(), revision=1).status_code == 302
    assert post(owner, path, action="reschedule", key=key(), revision=1, start=second).status_code == 302
    assert post(owner, path, action="cancel", key=key(), revision=1).status_code == 409
    cancel = dict(action="cancel", key=key(), revision=2)
    for _ in range(2):
        assert post(owner, path, **cancel).status_code == 302
    assert "Cancelled" in owner.get(path).text
    with app.app_context():
        assert sum(slot.reserved for slot in BookingSlot.query) == 0
        actions = AppointmentHistory.query.filter_by(appointment_id=path.split("/")[-1]).order_by(AppointmentHistory.id)
        assert [item.action for item in actions] == ["requested", "book", "reschedule", "cancel"]


@pytest.mark.parametrize("same_request", [False, True])
def test_concurrent_last_seat(app, branch, schedule, same_request):
    first, _ = schedule
    a = owner_client(app)
    b = owner_client(app, "other")
    if same_request:
        b = app.test_client()
        b.set_cookie("session", a.get_cookie("session").value)
    barrier = Barrier(2)
    common = key()

    def submit(client):
        token = csrf_from(client.get("/account").text)
        barrier.wait(timeout=10)
        return client.post(f"/places/{branch}/book", data=dict(
            csrf_token=token, start=first, key=common if same_request else key(),
        ))

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(submit, (a, b)))
    assert sorted(r.status_code for r in responses) == ([302, 302] if same_request else [302, 409])
    if same_request:
        assert responses[0].location == responses[1].location
    with app.app_context():
        assert Appointment.query.count() == 1
        assert db.session.get(BookingSlot, (branch, first)).reserved == 1


@pytest.mark.parametrize("outcome", ["completed", "no_show"])
def test_assigned_team_and_visibility(app, branch, schedule, outcome, monkeypatch):
    start, second = schedule
    customer, team = owner_client(app), owner_client(app, "helper")
    url = f"/business/places/{branch}/bookings"
    assert team.get(url).status_code == 404
    with app.app_context():
        uid = PetOwner.query.filter_by(username="helper").one().id
        db.session.add(BranchStaff(place_id=branch, owner_id=uid))
        db.session.commit()
    ref = book(customer, branch, start).location.split("/")[-1]
    assert "Oak Veterinary" in team.get(url).text
    assert post(team, url, action="slot", capacity=2).status_code == 403
    assert post(team, url, action=outcome, reference=ref, revision=1, key=key()).status_code == 409
    with app.app_context():
        db.session.add(Suspension(place_id=branch))
        db.session.commit()
    assert book(customer, branch, second).status_code == 404
    assert team.get(url).status_code == 404
    with app.app_context():
        db.session.delete(db.session.get(Suspension, branch))
        db.session.commit()
    monkeypatch.setattr(booking, "now", lambda: start + 1)
    assert post(team, url, action=outcome, reference=ref, revision=1, key=key()).status_code == 302
    with app.app_context():
        assert db.session.get(Appointment, ref).state == outcome


def test_manager_capacity_and_admin_support(app, admin, branch, schedule):
    start, _ = schedule
    manager = owner_client(app, "manager")
    with app.app_context():
        db.session.add(BranchManager(place_id=branch, owner_id=PetOwner.query.one().id))
        db.session.commit()
    url = f"/business/places/{branch}/bookings"
    assert post(manager, url, action="mode", mode="external").status_code == 403
    with app.app_context():
        booking.edit_slot(branch, start, 2)
        db.session.commit()
    a, b = owner_client(app, "customer_a"), owner_client(app, "customer_b")
    ref = book(a, branch, start).location.split("/")[-1]
    assert book(b, branch, start).status_code == 302
    assert "2 / 2 reserved" in manager.get(url).text
    assert post(manager, url, action="remove", start=start).status_code == 409
    reviewer = app.test_client()
    login(reviewer)
    settings = f"/admin/places/{branch}/bookings"
    html = reviewer.get(settings).text
    assert ref[:10] in html and "customer_a" not in html
    assert post(reviewer, settings, action="cancel", reference=ref, key=key(), revision=1).status_code == 302
    assert "1 / 2 reserved" in manager.get(url).text


class FakeClinic:
    def __init__(self):
        self.start = booking.now() + 86400
        self.update = None
        self.requests = {}
        self.fail = False
        self.stale = False

    def inventory(self, place_id):
        if self.fail:
            raise TimeoutError()
        return clinic.Inventory(booking.now() - (120 if self.stale else 0), (self.start, self.start + 3600))

    def lookup(self, place_id, reference):
        if self.fail:
            raise TimeoutError()
        return self.update

    def submit(self, command):
        self.requests.setdefault(command.request_key, command)
        raise TimeoutError("Delivery outcome unknown")

    def event(self, version, state, **changes):
        cmd = list(self.requests.values())[-1]
        self.update = replace(clinic.Snapshot(cmd.place_id, cmd.reference, cmd.request_key, "clinic-01",
                                              key(), version, state, cmd.starts_at), **changes)


@pytest.fixture
def remote(app, branch):
    fake = FakeClinic()
    app.config["CLINIC_ADAPTERS"] = {branch: fake}
    with app.app_context():
        db.session.add(BookingPolicy(place_id=branch, mode="connected"))
        db.session.commit()
    return fake


def test_clinic_timeout_missing_duplicate_late_and_recovery(app, branch, remote):
    owner = owner_client(app)
    request_key = key()
    path = book(owner, branch, remote.start, key=request_key).location
    assert book(owner, branch, remote.start, key=request_key).location == path
    assert "Waiting for the clinic" in owner.get(path).text
    assert "Confirmed" not in owner.get(path).text
    assert "Confirmed" not in owner.get("/account/appointments").text
    remote.fail = True
    assert post(owner, path, action="sync").status_code == 302
    remote.fail = False
    assert post(owner, path, action="sync").status_code == 302
    assert list(remote.requests) == [request_key]
    remote.event(1, "confirmed", place_id=branch + 1)
    post(owner, path, action="sync")
    assert "Confirmed" not in owner.get(path).text
    remote.event(3, "confirmed")
    result = app.test_cli_runner().invoke(args=["reconcile-appointments"])
    assert result.exit_code == 0 and "updated=1" in result.output
    assert "Confirmed" in owner.get(path).text
    post(owner, path, action="sync")
    remote.event(4, "cancelled", event_id=remote.update.event_id)
    post(owner, path, action="sync")
    remote.event(2, "declined")
    post(owner, path, action="sync")
    with app.app_context():
        assert Appointment.query.one().state == "confirmed"
        assert AppointmentHistory.query.filter_by(actor="clinic").count() == 1
        assert BookingSlot.query.count() == 0
    assert post(owner, path, action="reschedule", start=remote.start + 3600, key=key(), revision=2).status_code == 302
    assert "Requested time" in owner.get(path).text
    remote.event(5, "confirmed")
    post(owner, path, action="sync")
    with app.app_context():
        assert Appointment.query.one().starts_at == remote.start + 3600
    assert post(owner, path, action="cancel", key=key(), revision=4).status_code == 302
    assert "Waiting for the clinic" in owner.get(path).text
    remote.event(6, "cancelled")
    post(owner, path, action="sync")
    assert "Cancelled" in owner.get(path).text
    remote.event(7, "confirmed")
    post(owner, path, action="sync")
    with app.app_context():
        assert Appointment.query.one().state == "cancelled"


@pytest.mark.parametrize("state", ["expired", "declined"])
def test_connected_unavailable_inventory_and_request_outcome(app, branch, remote, state):
    owner = owner_client(app)
    url = f"/places/{branch}/book"
    remote.fail = True
    assert "unavailable" in owner.get(url).text
    assert book(owner, branch, remote.start).status_code == 409
    remote.fail, remote.stale = False, True
    assert book(owner, branch, remote.start).status_code == 409
    remote.stale = False
    path = book(owner, branch, remote.start).location
    remote.event(1, state)
    post(owner, path, action="sync")
    with app.app_context():
        assert Appointment.query.one().state == state


def test_connected_pending_update_and_missing_adapter(app, branch, remote):
    owner = owner_client(app)
    guest = app.test_client()
    detail = guest.get(f"/places/{branch}", headers={"Accept": "application/json"}).json
    assert detail["bookable"] and detail["booking_url"] is None
    assert "example.com/book" not in guest.get(f"/places/{branch}").text
    url = f"/places/{branch}/book"
    assert owner.post(url, data=dict(start=remote.start, key=key())).status_code == 302
    with app.app_context():
        assert Appointment.query.count() == 0
    path = book(owner, branch, remote.start).location
    remote.event(1, "pending")
    post(owner, path, action="sync")
    assert "Confirmed" not in owner.get(path).text
    assert post(owner, path, action="completed", revision=2, key=key()).status_code == 409
    app.config["CLINIC_ADAPTERS"] = {}
    assert "unavailable" in owner.get(url).text
    post(owner, path, action="sync")
    with app.app_context():
        assert Appointment.query.one().state == "pending"
        assert Appointment.query.one().clinic_version == 1
