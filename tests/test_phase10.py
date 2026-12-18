from io import BytesIO
import re

import pytest

from app.extensions import db
from app.models import (
    BranchManager, BranchStaff, BusinessOwner, Place, ReviewEvent, ReviewRequest, Service, Species,
)
from tests.test_phase1 import login
from tests.test_phase2_geo import add_place
from tests.test_phase9 import owner_client


PROOF = b"%PDF-1.4\nsynthetic fixture only\n%%EOF"


def csrf_from(html):
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


@pytest.fixture
def reviewer(app, admin):
    client = app.test_client()
    login(client)
    return client


def post(client, path, **values):
    token = csrf_from(client.get("/admin/places" if path.startswith("/admin") else "/account").text)
    return client.post(path, data=dict(csrf_token=token, **values))


def proposal(client, path, place_type, **values):
    payload = dict(name="Happy Pets", business_name="Happy Group", latitude="31.51",
                   longitude="74.31", place_type_id=place_type, phone="12345678",
                   note="Authorized representative", proof=(BytesIO(PROOF), "proof.pdf"))
    return post(client, path, **{**payload, **values})


def evidence(client, rid):
    return post(client, f"/admin/reviews/{rid}/evidence")


def decision(client, rid, value="approved", reason="Checked by reviewer"):
    return post(client, f"/admin/reviews/{rid}", decision=value, reason=reason, attest="yes")


def latest(app):
    with app.app_context():
        return ReviewRequest.query.order_by(ReviewRequest.id.desc()).first().id


def approve(app, client):
    rid = latest(app)
    proof = evidence(client, rid)
    assert proof.data == PROOF
    assert proof.cache_control.no_store
    assert proof.headers["Content-Disposition"].startswith("attachment")
    assert decision(client, rid).status_code == 302
    return rid


def test_new_business_review_revision_publication_and_history(app, place_type, reviewer):
    provider = owner_client(app)
    assert "Register a business" in provider.get("/business").text
    assert "Private evidence" in provider.get("/business/register").text
    assert proposal(provider, "/business/register", place_type, is_public="y").status_code == 302
    rid = latest(app)
    assert "Happy Pets" in reviewer.get("/admin/reviews").text
    assert "Happy Pets" in reviewer.get(f"/admin/reviews/{rid}").text
    assert decision(reviewer, rid).status_code == 409
    assert decision(reviewer, rid, "changes", "").status_code == 400
    assert decision(reviewer, rid, "changes", "Confirm address").status_code == 302
    assert "Confirm address" in provider.get("/business").text
    revise = f"/business/requests/{rid}/revise"
    assert "Happy Pets" in provider.get(revise).text
    assert proposal(provider, revise, place_type, address="Main street").status_code == 302
    assert provider.get(revise).status_code == 409
    with app.app_context():
        assert Place.query.count() == 0
    revised = approve(app, reviewer)
    assert decision(reviewer, revised).status_code == 409
    with app.app_context():
        branch = Place.query.one()
        pid = branch.id
        bid = branch.business.id
        assert not branch.is_public and branch.business.name == "Happy Group"
        assert BusinessOwner.query.one().owner_id == BranchManager.query.one().owner_id
        assert db.session.get(ReviewRequest, revised).previous_id == rid
        assert [x.action for x in ReviewEvent.query.order_by(ReviewEvent.id)] == [
            "submitted", "changes", "resubmitted", "evidence_access", "approved",
        ]
    assert provider.get(f"/places/{pid}").status_code == 404
    edit = f"/admin/places/{pid}/edit"
    assert "Manage publication" in reviewer.get(edit).text
    assert post(reviewer, edit, name="Happy Pets", place_type_id=place_type,
                latitude=31.5, longitude=74.3, is_public="y", is_active="y").status_code == 302
    assert provider.get(f"/places/{pid}").status_code == 404
    publication = f"/admin/places/{pid}/publication"
    assert post(reviewer, publication, action="publish", reason="Ready").status_code == 302
    assert "Branch ownership verified" in provider.get(f"/places/{pid}").text
    assert "Happy Pets" in provider.get("/business").text
    duplicate = proposal(provider, "/business/register", place_type, latitude=31.5, longitude=74.3)
    assert "matching listing" in duplicate.text
    assert proposal(provider, f"/business/{bid}/branches/new", place_type, name="South", latitude=31.45).status_code == 302
    approve(app, reviewer)
    with app.app_context():
        assert {b.business.id for b in Place.query} == {bid}
        assert BranchManager.query.count() == 2


def test_duplicate_claim_private_evidence_and_self_review(app, place_type, reviewer):
    pid = add_place(app, place_type, "Clinic", 31, 74)
    provider = owner_client(app)
    unrelated = owner_client(app, "other")
    path = f"/business/places/{pid}/claim"
    assert "Claim this branch" in provider.get(path).text
    assert proposal(provider, path, place_type).status_code == 302
    assert proposal(unrelated, path, place_type).status_code == 409
    rid = latest(app)
    for person in (provider, unrelated):
        token = csrf_from(person.get("/account").text)
        response = person.post(f"/admin/reviews/{rid}/evidence", data={"csrf_token": token})
        assert response.status_code == 302 and PROOF not in response.data
        assert person.get(f"/admin/reviews/{rid}").status_code == 302
    assert decision(reviewer, rid, "rejected", "Need proof").status_code == 302
    assert "Need proof" in provider.get("/business").text
    same_name = owner_client(app, "admin")
    assert proposal(same_name, path, place_type).status_code == 302
    rid = latest(app)
    assert reviewer.get(f"/admin/reviews/{rid}").status_code == 403
    assert evidence(reviewer, rid).status_code == 403
    assert decision(reviewer, rid).status_code == 403


def test_staff_scope_and_pending_edits(app, place_type, reviewer):
    pid = add_place(app, place_type, "Original", 31.51, 74.31)
    other = add_place(app, place_type, "Sibling", 31.5, 74.3)
    manager = owner_client(app)
    staff = owner_client(app, "helper")
    base = f"/business/places/{pid}"
    assert proposal(manager, base + "/claim", place_type).status_code == 302
    approve(app, reviewer)
    assert manager.get(base + "/claim").status_code == 404
    assert staff.get(base + "/edit").status_code == 404
    assert manager.get(f"/business/places/{other}/edit").status_code == 404
    assert post(manager, base + "/staff", action="add", username="helper").status_code == 302
    assert staff.get(base + "/staff").status_code == 404
    assert staff.get(f"/business/places/{other}/edit").status_code == 404
    assert "Original" in staff.get(base + "/edit").text
    with app.app_context():
        account = BranchStaff.query.one().owner_id
        service, animal = Service(key="exam", label="Exam"), Species(key="cats", label="Cats")
        db.session.add_all([service, animal])
        db.session.commit()
        pair = f"{service.id}:{animal.id}"
    assert proposal(staff, base + "/edit", place_type, offerings=[pair]).status_code == 302
    assert "Original" in manager.get(f"/places/{pid}").text
    rid = latest(app)
    assert post(manager, base + "/staff", action="remove", user=account).status_code == 302
    assert staff.get(base + "/edit").status_code == 404
    evidence(reviewer, rid)
    assert decision(reviewer, rid).status_code == 409
    assert decision(reviewer, rid, "rejected").status_code == 302
    assert proposal(manager, base + "/edit", place_type, offerings=[pair], business_id=999).status_code == 302
    approve(app, reviewer)
    page = manager.get(f"/places/{pid}").text
    assert "Happy Pets" in page and "Exam" in page
    assert proposal(manager, base + "/edit", place_type, name="Next").status_code == 302
    with app.app_context():
        db.session.get(Place, pid).name = "Admin update"
        db.session.commit()
    rid = latest(app)
    evidence(reviewer, rid)
    assert decision(reviewer, rid).status_code == 409
    assert "Admin update" in manager.get(f"/places/{pid}").text


def test_reports_and_suspension_hide_all_public_surfaces(app, place_type, reviewer):
    pid = add_place(app, place_type, "Original", 31.51, 74.31)
    guest = app.test_client()
    path = f"/places/{pid}"
    token = csrf_from(guest.get(path).text)
    assert guest.post(path + "/report", data=dict(csrf_token=token, reason="Wrong address")).status_code == 302
    rid = latest(app)
    assert "Wrong address" in reviewer.get(f"/admin/reviews/{rid}").text
    assert decision(reviewer, rid, "resolved").status_code == 302
    route = f"/admin/places/{pid}/publication"
    assert post(reviewer, route, action="suspend", reason="Investigating").status_code == 302
    assert guest.get(path).status_code == 404
    assert guest.get(path, headers={"Accept": "application/json"}).status_code == 404
    for url in ("/api/places/nearby?lat=31.51&lng=74.31&radius_km=5",
                "/api/places/viewport?west=74&east=75&south=31&north=32"):
        assert guest.get(url).json["total_count"] == 0
    assert "Investigating" in reviewer.get(route).text
    assert post(reviewer, route, action="restore", reason="Cleared").status_code == 302
    assert guest.get(path).status_code == 200


def test_bad_evidence_and_csrf(app, place_type):
    provider = owner_client(app)
    assert provider.post("/business/register").status_code == 302
    for payload in (b"not a pdf", b"%PDF-" + b"0" * (2 * 1024 * 1024)):
        response = proposal(provider, "/business/register", place_type, proof=(BytesIO(payload), "file.pdf"))
        assert "Upload a PDF" in response.text
    with app.app_context():
        assert ReviewRequest.query.count() == 0
    response = proposal(provider, "/business/register", place_type,
                        proof=(BytesIO(b"%PDF-" + b"0" * (3 * 1024 * 1024)), "huge.pdf"))
    assert response.status_code == 413


def test_another_reviewer_cannot_reuse_document_access(app, place_type, reviewer):
    from app.models import AdminUser

    provider = owner_client(app)
    assert proposal(provider, "/business/register", place_type).status_code == 302
    rid = latest(app)
    assert evidence(reviewer, rid).status_code == 200
    with app.app_context():
        second = AdminUser(username="second_reviewer")
        second.set_password("another-reviewer-fixture")
        db.session.add(second)
        db.session.commit()
    other = app.test_client()
    login(other, "second_reviewer", "another-reviewer-fixture")
    assert decision(other, rid).status_code == 409
    assert evidence(other, rid).status_code == 200
    assert decision(other, rid).status_code == 302
    assert decision(reviewer, rid, "rejected").status_code == 409
    with app.app_context():
        assert Place.query.count() == 1
        assert ReviewEvent.query.filter_by(action="approved").count() == 1


def test_unrelated_accounts_cannot_revise_or_add_branches(app, reviewer, place_type):
    first = owner_client(app)
    other = owner_client(app, "other")
    assert proposal(first, "/business/register", place_type).status_code == 302
    rid = latest(app)
    assert decision(reviewer, rid, "changes").status_code == 302
    revise = f"/business/requests/{rid}/revise"
    assert other.get(revise).status_code == 404
    assert proposal(first, revise, place_type).status_code == 302
    approve(app, reviewer)
    with app.app_context():
        bid = BusinessOwner.query.one().business_id
    assert proposal(other, f"/business/{bid}/branches/new", place_type, name="Unrelated").status_code == 404
