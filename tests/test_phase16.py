import json
from time import time

import pytest

from app.extensions import db
from app.models import ArrivalGuide, BranchManager, PetOwner, Place
from app.services.arrival import location_digest, validate_outline
from tests.test_phase1 import login
from tests.test_phase2_geo import add_place
from tests.test_phase10 import post


RING = [[73.9998, 30.9998], [74.0002, 30.9998], [74.0002, 31.0002],
        [73.9998, 31.0002], [73.9998, 30.9998]]


@pytest.mark.parametrize("ring", [
    RING[:-1], RING[:2], [RING], [[True, 31]] * 4, [[74, 31]] * 4,
    [RING[i] for i in (0, 2, 1, 3, 0)],
    [[lng + .0004, lat] for lng, lat in RING],
    [[lng, lat + .0002] for lng, lat in RING],
    [[73, 30], [75, 30], [75, 32], [73, 32], [73, 30]],
])
def test_reject_unreliable_geometry(ring):
    with pytest.raises(ValueError):
        validate_outline(ring, Place(latitude=31, longitude=74))


@pytest.fixture
def setup(app, admin, place_type):
    id = add_place(app, place_type, "Practice", 31, 74)
    reviewer = app.test_client()
    login(reviewer)
    with app.app_context():
        digest = location_digest(db.session.get(Place, id))
    fields = dict(entrance="Blue gate", parking="West lot", evidence="private survey",
                  outline=json.dumps(RING), location=digest, verified="yes")
    return reviewer, id, fields


def test_arrival_authorization_publication_and_withdrawal(app, setup):
    reviewer, id, fields = setup
    guest = app.test_client()
    edit = f"/admin/places/{id}/arrival"
    url = f"/api/places/{id}/arrival"
    assert guest.get(edit).location.startswith("/admin/login")
    assert guest.get(url).json["guide"] is None
    assert reviewer.get(edit).cache_control.no_store
    assert not reviewer.post(edit, data=fields).status_code == 200
    assert guest.get(url).json["guide"] is None
    for invalid in [dict(verified=""), dict(evidence=""), dict(outline="null"),
                    dict(location="old"), dict(outline="not json"), dict(entrance="a"*241)]:
        assert post(reviewer, edit, **{**fields, **invalid}).status_code == 400
    assert post(reviewer, edit, **fields).status_code == 302
    assert reviewer.get(edit).status_code == 200
    result = guest.get(url)
    assert result.cache_control.no_store and result.json["guide"]["footprint"] == RING
    profile = guest.get(f"/places/{id}").text
    assert "Blue gate" in profile and "West lot" in profile
    assert "private survey" not in result.text + profile
    assert post(reviewer, edit, **{**fields, "outline": "", "parking": "<b>South</b>"}).status_code == 302
    assert guest.get(url).json["guide"]["footprint"] is None
    assert "&lt;b&gt;South" in guest.get(f"/places/{id}").text
    assert post(reviewer, edit, action="withdraw").status_code == 302
    assert guest.get(url).json["guide"] is None


def test_moved_expired_hidden_and_conflict(app, setup):
    reviewer, id, fields = setup
    guest = app.test_client()
    edit = f"/admin/places/{id}/arrival"
    url = f"/api/places/{id}/arrival"
    assert post(reviewer, edit, **fields).status_code == 302
    with app.app_context():
        guide = db.session.get(ArrivalGuide, id)
        place = db.session.get(Place, id)
        for bad in (time() - 91 * 86400, time() + 3600):
            guide.verified_at = int(bad)
            db.session.commit()
            assert guest.get(url).json["guide"] is None
        guide.verified_at = int(time())
        place.latitude += .00001
        db.session.commit()
        assert guest.get(url).json["guide"] is None
        assert post(reviewer, edit, **fields).status_code == 400
        place.is_public = False
        db.session.commit()
        assert guest.get(url).status_code == 404
        owner = PetOwner(username="admin", password_hash="test")
        db.session.add(owner)
        db.session.flush()
        db.session.add(BranchManager(place_id=id, owner_id=owner.id))
        db.session.commit()
    assert reviewer.get(edit).status_code == 403
    assert post(reviewer, edit, action="withdraw").status_code == 403


def test_sensitive_responses_are_no_store(app, admin):
    client = app.test_client()
    for url in ("/find-care", "/emergency", "/admin/login", "/account/login",
                "/api/places/nearby?lat=31&lng=74&radius_km=5"):
        assert client.get(url).cache_control.no_store
    login(client)
    assert client.get("/admin/places").cache_control.no_store
