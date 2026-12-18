import re
from datetime import timedelta
from uuid import uuid4

import pytest

from app.extensions import db
from app.models import (
    BookingPolicy, BookingSlot, BranchManager, BranchStaff, Business, BusinessMetric,
    BusinessOwner, PetOwner, Place, SandboxSubscription, Suspension, utcnow,
)
from app.services import metrics
from tests.test_phase1 import login
from tests.test_phase2_geo import add_place
from tests.test_phase9 import owner_client
from tests.test_phase10 import post
from tests.test_phase11 import search
from tests.test_phase12 import FakeClinic, book


@pytest.fixture
def locations(app, place_type):
    first = add_place(app, place_type, "Oak North", 31.501, 74.30,
                      business=Business(name="Oak Group"), whatsapp="+923001112222")
    second = add_place(app, place_type, "Oak South", 31.502, 74.30)
    third = add_place(app, place_type, "Independent", 31.503, 74.30, business=Business(name="Other Group"))
    with app.app_context():
        business = db.session.get(Place, first).business
        db.session.get(Place, second).business = business
        db.session.commit()
        return business.id, first, second, third


@pytest.fixture
def owner(app, locations):
    client = owner_client(app)
    with app.app_context():
        db.session.add(BusinessOwner(business_id=locations[0], owner_id=PetOwner.query.one().id))
        db.session.commit()
    return client


@pytest.fixture
def operator(app, admin):
    client = app.test_client()
    login(client)
    return client


def item(pid, kind="impression", source="organic"):
    return dict(id=uuid4().hex, place_id=pid, kind=kind, source=source)


def send(client, *events):
    token = re.search(r'data-csrf="([^"]+)"', client.get("/find-care").text).group(1)
    return client.post("/api/metrics", json=list(events), headers={"X-CSRFToken": token})


def test_retries_channels_and_minimized_fields(app, locations):
    bid, pid, _, _ = locations
    guest = app.test_client()
    batch = [item(pid), item(pid, "profile", "profile"), item(pid, "call"),
             item(pid, "directions"), item(pid, "whatsapp", "profile")]
    assert guest.post("/api/metrics", json=batch).status_code == 400
    for _ in range(2):
        assert send(guest, *batch, batch[0]).status_code == 204
    for bad in (dict(item(pid), lat=31.1), dict(item(pid), query="private"),
                dict(item(pid), user_id=3), item(pid, "request"), item(pid, "confirmation", "booking"),
                dict(item(pid), id="personal"), dict(item(pid), source=["profile"])):
        assert send(guest, bad).status_code == 400
    assert send(guest, item(pid, source="sponsored")).status_code == 204
    with app.app_context():
        assert set(BusinessMetric.__table__.columns.keys()) == {
            "digest", "kind", "business_id", "place_id", "day", "source"
        }
        assert BusinessMetric.query.count() == 5
        assert all(row.business_id == bid and row.place_id == pid for row in BusinessMetric.query)
        assert set(metrics.report(bid, [pid], 7)["totals"].values()) == {0, 1}
        db.session.add(Suspension(place_id=pid))
        db.session.commit()
    send(guest, item(pid))
    with app.app_context():
        assert BusinessMetric.query.count() == 5


def test_empty_report_owner_and_manager_scope(app, locations, owner):
    bid, first, second, third = locations
    business_url = f"/business/{bid}/analytics"
    branch_url = f"/business/places/{first}/analytics"
    empty = owner.get(business_url)
    assert empty.status_code == 200 and empty.cache_control.no_store
    assert "No activity recorded" in empty.text
    assert owner.get(business_url + "?days=30").status_code == 403
    assert owner.get(business_url + "?days=999").status_code == 400
    assert owner.get(f"/business/places/{third}/analytics").status_code == 404
    guest = app.test_client()
    assert guest.get(business_url).status_code == 302
    send(guest, item(first), item(second), item(third))
    assert 'data-metric="impression"' in owner.get(business_url).text
    assert "Independent" not in owner.get(business_url).text
    manager = owner_client(app, "manager")
    staff = owner_client(app, "staff")
    with app.app_context():
        for model, name in [(BranchManager, "manager"), (BranchStaff, "staff")]:
            db.session.add(model(place_id=first, owner_id=PetOwner.query.filter_by(username=name).one().id))
        db.session.commit()
        assert metrics.report(bid, [first, second], 7)["totals"]["impression"] == 2
    for client in (manager, staff):
        assert client.get(business_url).status_code == 404
        assert client.get(f"/business/places/{second}/analytics").status_code == 404
        html = client.get(branch_url + f"?place_id={third}").text
        assert "Oak North" in html and "Oak South" not in html and "Independent" not in html
    with app.app_context():
        BranchStaff.query.delete()
        db.session.commit()
    assert staff.get(branch_url).status_code == 404


def test_tenant_snapshot_survives_transfer_without_disclosure(app, locations):
    old, first, _, other = locations
    guest = app.test_client()
    send(guest, item(first))
    with app.app_context():
        place = db.session.get(Place, first)
        place.business = db.session.get(Place, other).business
        db.session.commit()
        new = place.business.id
    send(guest, item(first))
    with app.app_context():
        assert metrics.report(new, [first], 7)["totals"]["impression"] == 1
        assert metrics.report(old, [first], 7)["totals"]["impression"] == 1


def test_sandbox_expiry_ads_and_emergency_isolation(app, locations, owner, operator):
    bid, first, second, third = locations
    plan = f"/admin/businesses/{bid}/plan"
    dashboard = f"/business/{bid}/analytics"
    guest = app.test_client()
    nearby = "/api/places/nearby?lat=31.5&lng=74.3&radius_km=5"
    viewport = "/api/places/viewport?south=31.4&north=31.6&west=74.2&east=74.4"
    original = {url: guest.get(url).json for url in (nearby, viewport)}
    assert owner.get(plan).status_code == 302
    assert operator.get(plan).status_code == 200
    assert post(operator, plan, action="activate").status_code == 302
    assert "UTC" in operator.get(plan).text
    assert owner.get(dashboard + "?days=90").status_code == 200
    assert post(operator, plan, action="placement", place_id=second).status_code == 403
    app.config["SPONSORED_PLACEMENTS_ENABLED"] = True
    assert post(operator, plan, action="placement", place_id=third).status_code == 400
    assert post(operator, plan, action="placement", place_id=second).status_code == 302
    for url, baseline in original.items():
        assert guest.get(url).json == baseline
        response = guest.get(url + "&include_sponsored=1")
        assert response.cache_control.no_store
        data = response.json
        placement = data.pop("sponsored")
        assert data == baseline and placement["label"] == "Sponsored"
        assert placement["place"]["id"] == second
    assert "sponsored" not in guest.get(nearby + "&include_sponsored=1&limit=1").json
    assert "Branch ownership verified" not in guest.get(f"/places/{second}").text
    emergency = search(guest, include_sponsored=1)
    assert "sponsored" not in emergency.text.lower() and "metrics.js" not in emergency.text
    send(guest, item(second, source="sponsored"))
    with app.app_context():
        assert metrics.report(bid, [second], 7)["sponsored"]["impression"] == 1
        db.session.add(Suspension(place_id=second))
        db.session.commit()
    assert "sponsored" not in guest.get(nearby + "&include_sponsored=1").json
    with app.app_context():
        Suspension.query.delete()
        sub = db.session.get(SandboxSubscription, bid)
        sub.expires_at = int(utcnow().timestamp())
        assert not metrics.active(sub, sub.expires_at)
        db.session.commit()
    assert "sponsored" not in guest.get(nearby + "&include_sponsored=1").json
    assert owner.get(dashboard + "?days=90").status_code == 403
    assert "expired" in operator.get(plan).text
    assert post(operator, plan, action="activate").status_code == 302
    assert post(operator, plan, action="cancel").status_code == 302
    assert owner.get(dashboard + "?days=30").status_code == 403


def test_reporting_window_includes_today(app, locations):
    bid, pid, _, _ = locations
    with app.app_context():
        for offset in (-90, -89, -30, -29, -7, -6, 0, 1):
            db.session.add(BusinessMetric(digest=uuid4().hex, day=utcnow().date() + timedelta(days=offset),
                                          kind="profile", source="profile", business_id=bid, place_id=pid))
        db.session.commit()
        for days, expected in ((7, 2), (30, 4), (90, 6)):
            result = metrics.report(bid, [pid], days)
            assert len(result["daily"]) == days
            assert result["totals"]["profile"] == sum(result["daily"].values()) == expected


def test_disabled_flag_and_active_transfer_block_placement(app, locations, operator):
    bid, first, _, third = locations
    plan = f"/admin/businesses/{bid}/plan"
    guest = app.test_client()
    query = "/api/places/nearby?lat=31.5&lng=74.3&radius_km=5&include_sponsored=1"
    app.config["SPONSORED_PLACEMENTS_ENABLED"] = True
    assert post(operator, plan, action="activate").status_code == 302
    assert post(operator, plan, action="placement", place_id=first).status_code == 302
    assert guest.get(query).json["sponsored"]["place"]["id"] == first
    app.config["SPONSORED_PLACEMENTS_ENABLED"] = False
    assert "sponsored" not in guest.get(query).json
    assert 'id="sponsored-placement"' not in guest.get("/find-care").text
    app.config["SPONSORED_PLACEMENTS_ENABLED"] = True
    with app.app_context():
        db.session.get(Place, first).business = db.session.get(Place, third).business
        db.session.commit()
    assert "sponsored" not in guest.get(query).json


def test_conflicted_admin_cannot_enable_own_plan(app, locations, operator):
    bid = locations[0]
    owner_client(app, "admin")
    with app.app_context():
        db.session.add(BusinessOwner(business_id=bid, owner_id=PetOwner.query.one().id))
        db.session.commit()
    path = f"/admin/businesses/{bid}/plan"
    assert operator.get(path).status_code == 403
    assert post(operator, path, action="activate").status_code == 403


@pytest.mark.parametrize("mode", ["internal", "connected"])
def test_booking_facts_only_once_even_after_reschedule(app, locations, mode):
    bid, pid, _, _ = locations
    fake = FakeClinic()
    app.config["CLINIC_ADAPTERS"] = {pid: fake}
    with app.app_context():
        db.session.add(BookingPolicy(place_id=pid, mode=mode))
        if mode == "internal":
            for start in [fake.start, fake.start + 3600]:
                db.session.add(BookingSlot(place_id=pid, starts_at=start, capacity=1))
        db.session.commit()
    person = owner_client(app)
    request_key = uuid4().hex
    path = book(person, pid, fake.start, key=request_key).location
    assert book(person, pid, fake.start, key=request_key).location == path
    if mode == "connected":
        with app.app_context():
            assert BusinessMetric.query.filter_by(kind="confirmation").count() == 0
        fake.event(1, "confirmed")
        post(person, path, action="sync")
        post(person, path, action="sync")
    revision = 1 if mode == "internal" else 2
    assert post(person, path, action="reschedule", start=fake.start + 3600,
                revision=revision, key=uuid4().hex).status_code == 302
    if mode == "connected":
        fake.event(2, "confirmed")
        post(person, path, action="sync")
    with app.app_context():
        totals = metrics.report(bid, [pid], 7)["totals"]
        assert totals["request"] == totals["confirmation"] == 1
        assert BusinessMetric.query.count() == 2
