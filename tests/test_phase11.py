from datetime import datetime, timedelta, timezone

import pytest

from app.extensions import db
from app.models import (
    BranchAvailability, BranchManager, PetOwner, ReviewEvent, Species, Suspension, utcnow,
)
from app.services.availability import availability, opening_status, read_schedule
from tests.test_phase1 import login
from tests.test_phase2_geo import add_place
from tests.test_phase9 import owner_client
from tests.test_phase10 import csrf_from, post


def schedule(**values):
    zone, weekly, special = read_schedule({"zone": "Asia/Karachi", **values})
    return BranchAvailability(zone=zone, weekly=weekly, special=special,
                              emergency_capable=True, animals=["cat"])


def test_overnight_and_split_shifts_in_branch_timezone():
    monday = datetime(2026, 12, 21, 15, tzinfo=timezone.utc)  # 20:00 in Karachi
    record = schedule(Monday="09:00-12:00, 20:00-03:00", Tuesday="closed")
    for offset, expected in [(-660, "Open"), (-480, "Closed"), (-1, "Closed"), (0, "Open"),
                             (240, "Open"), (419, "Open"), (420, "Closed"), (1680, "Unknown")]:
        assert opening_status(record, monday + timedelta(minutes=offset)) == expected
    assert opening_status(None, monday) == "Unknown"
    assert opening_status(schedule(Monday="00:00-24:00"), monday) == "Open"


def test_special_date_replaces_carry_and_can_extend_to_tomorrow():
    midnight = datetime(2026, 12, 21, 19, tzinfo=timezone.utc)
    record = schedule(Monday="18:00-05:00", Tuesday="00:00-24:00",
                      special="2026-12-22 closed\n2026-12-23 21:00-02:00")
    assert opening_status(record, midnight) == "Closed"
    assert opening_status(record, midnight + timedelta(hours=15)) == "Closed"
    assert opening_status(record, midnight + timedelta(hours=49)) == "Open"
    assert opening_status(record, midnight + timedelta(hours=50)) == "Unknown"


@pytest.mark.parametrize("bad", [
    {"zone": "Bad/City"}, {"Monday": "00:00-00:00"}, {"Tuesday": "05:00-25:00"},
    {"special": "2026-12-25 closed\n2026-12-25 09:00-16:00"},
    {"special": "2026-02-29 closed"}, {"Friday": "06:00-09:00,08:00-11:00"},
])
def test_invalid_schedules(bad):
    with pytest.raises(ValueError):
        schedule(**bad)


def test_emergency_expiry_and_future_confirmation(app):
    record = schedule(Monday="00:00-24:00")
    now = datetime(2026, 12, 21, 9, tzinfo=timezone.utc)
    with app.app_context():
        assert availability(record, now)["hours"] == "Open"
        assert availability(record, now)["emergency"] == "Unknown"
        record.confirmed_at = int(now.timestamp())
        record.expires_at = record.confirmed_at + 120
        record.source, record.accepting = "Branch manager", True
        assert availability(record, now - timedelta(seconds=1))["emergency"] == "Unknown"
        assert availability(record, now + timedelta(seconds=119))["emergency"] == "Available"
        assert availability(record, now + timedelta(seconds=120))["emergency"] == "Unknown"
        app.config["EMERGENCY_FRESHNESS_MINUTES"] = 1
        assert availability(record, now + timedelta(seconds=60))["emergency"] == "Unknown"
        record.accepting = False
        assert availability(record, now)["emergency"] == "Unavailable"


def search(client, **values):
    data = dict(lat="31.5", lng="74.3", radius="5", csrf_token=csrf_from(client.get("/emergency").text))
    return client.post("/emergency", data={**data, **values})


def test_emergency_eligibility_distance_and_no_paid_order(app, place_type):
    guest = app.test_client()
    assert "No recently confirmed" in search(guest).text
    with app.app_context():
        db.session.add(Species(key="cat", label="Cats"))
        db.session.commit()
    now = int(utcnow().timestamp())
    for name, offset in [("Stale", 0), ("Nearest", 1), ("Further", 2), ("Dogs only", 3),
                         ("Suspended", 4), ("Wider", 7), ("No phone", 0), ("Unavailable team", 1)]:
        pid = add_place(app, place_type, name, 31.5 + offset / 111, 74.3,
                        phone=None if name == "No phone" else "+92 300 1112222")
        with app.app_context():
            row = schedule()
            row.place_id = pid
            row.confirmed_at = now - (4000 if name == "Stale" else 10)
            row.expires_at = row.confirmed_at + 1800
            row.source, row.accepting = "Admin phone check", name != "Unavailable team"
            if name == "Dogs only":
                row.animals = ["dog"]
            if name == "Suspended":
                db.session.add(Suspension(place_id=pid))
            db.session.add(row)
            db.session.commit()
    page = search(guest, animal="cat", sponsored="Further", sort="paid")
    assert page.cache_control.no_store
    html = page.text
    assert html.index("Nearest") < html.index("Further") < html.index("Stale") < html.index("Unavailable team")
    assert 'href="tel:+923001112222"' in html and "Directions" in html
    assert "Emergency · Unknown" in html and "Last confirmed" in html
    assert all(name not in html for name in ("Sponsored", "Dogs only", "Suspended", "No phone", "Wider"))
    assert "Wider" in search(guest, radius=10).text
    assert search(guest, radius=50).status_code == 400
    assert search(guest, animal="bogus").status_code == 400
    assert "valid latitude" in search(guest, lat="NaN").text


def test_manual_search_outage_and_gps_fallback(app, monkeypatch):
    guest = app.test_client()
    service = app.extensions["geocoding_service"]

    def offline(query):
        raise TimeoutError()

    monkeypatch.setattr(service.provider, "search", offline)
    page = search(guest, action="area", area="Mall Road")
    assert "Area search is unavailable" in page.text and "Enter coordinates" in page.text
    assert "No recently confirmed" in search(guest).text


def test_admin_and_manager_scope_and_public_hours(app, admin, place_type):
    pid = add_place(app, place_type, "Clinic", 31.5, 74.3, opening_hours="Always open")
    guest, reviewer = app.test_client(), app.test_client()
    login(reviewer)
    owner, other = owner_client(app), owner_client(app, "unrelated")
    with app.app_context():
        db.session.add(Species(key="cat", label="Cats"))
        db.session.add(BranchManager(place_id=pid, owner_id=PetOwner.query.filter_by(username="paws").one().id))
        db.session.commit()
    path = f"/admin/places/{pid}/availability"
    manager = f"/business/places/{pid}/availability"
    endpoint = f"/api/places/{pid}/availability"
    assert guest.get(endpoint).json["hours"] == "Unknown"
    assert guest.get(path).status_code == 302
    assert other.get(manager).status_code == 404
    assert post(owner, manager, action="settings").status_code == 403
    assert post(reviewer, path, action="settings", zone="UTC", capable="yes").status_code == 422
    assert post(reviewer, path, action="settings", zone="Asia/Karachi", Monday="10:00-19:00",
                special="2026-12-25 closed", capable="yes", animal="cat").status_code == 302
    assert "10:00-19:00" in reviewer.get(path).text
    assert "Always open" in guest.get(f"/places/{pid}").text
    assert guest.get(endpoint).json["emergency"] == "Unknown"
    assert post(owner, manager, action="available", source="fake", expires_at=9999999999).status_code == 302
    result = guest.get(endpoint)
    assert result.cache_control.no_store and result.json["source"] == "Branch manager"
    assert result.json["expires_at"] - result.json["confirmed_at"] == 1800
    assert "Emergency · Available" in guest.get(f"/places/{pid}").text
    assert post(reviewer, path, action="unavailable").status_code == 302
    assert guest.get(endpoint).json["emergency"] == "Unavailable"
    publication = f"/admin/places/{pid}/publication"
    assert post(reviewer, publication, action="suspend", reason="Check").status_code == 302
    assert guest.get(endpoint).status_code == 404
    assert post(owner, manager, action="available").status_code == 403
    assert post(reviewer, publication, action="restore", reason="Done").status_code == 302
    assert guest.get(endpoint).json["emergency"] == "Unknown"
    with app.app_context():
        assert ReviewEvent.query.filter_by(action="emergency_available", place_id=pid).count() == 1
