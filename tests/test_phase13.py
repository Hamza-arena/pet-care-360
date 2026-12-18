from uuid import uuid4

import pytest

from app.extensions import db
from app.models import (
    Appointment, AppointmentHistory, BranchManager, BranchStaff, Business, BusinessOwner,
    PetOwner, Place, Suspension, VisitReview, VisitReviewEvent,
)
from tests.test_phase1 import login
from tests.test_phase2_geo import add_place
from tests.test_phase9 import owner_client
from tests.test_phase10 import post


@pytest.fixture
def branch(app, place_type):
    return add_place(app, place_type, "Willow Vets", 31, 74, business=Business(name="Willow"))


@pytest.fixture
def moderator(app, admin):
    client = app.test_client()
    login(client)
    return client


def uid(name="paws"):
    return PetOwner.query.filter_by(username=name).one().id


def visit(app, branch, name="paws", state="completed", mode="internal"):
    reference = uuid4().hex
    with app.app_context():
        db.session.add(Appointment(
            id=reference, owner_id=uid(name), place_id=branch, state=state,
            mode=mode, starts_at=1700000000, request_key=uuid4().hex,
        ))
        db.session.commit()
    return f"/account/appointments/{reference}/review"


def write(client, path, rating=4, body="Careful and kind", revision=0):
    return post(client, path, rating=rating, body=body, revision=revision)


def summary(client, branch):
    return client.get(f"/api/places/{branch}/reviews").json


def test_visit_eligibility_ownership_privacy_and_duplicate(app, branch):
    person = owner_client(app)
    visitor = app.test_client()
    other = owner_client(app, "private_account")
    for state in ("pending", "confirmed", "cancelled", "no_show", "declined", "expired"):
        path = visit(app, branch, state=state)
        assert write(person, path).status_code == 403
        assert "Review this visit" not in person.get(path[:-7]).text
    assert write(person, visit(app, branch, mode="external")).status_code == 403
    path = visit(app, branch, name="private_account", mode="connected")
    assert visitor.get(path).status_code == 302
    assert write(person, path).status_code == 404
    assert "Review this visit" in other.get(path[:-7]).text
    assert other.post(path, data={"rating": 5, "body": "csrf"}).status_code == 302
    for rating, body in [(0, "ok"), (6, "ok"), ("4.5", "ok"), (1, "  "), (2, "a" * 1501)]:
        assert write(other, path, rating, body).status_code == 400
    assert write(other, path, 5, "<script>sample()</script>").status_code == 302
    assert write(other, path, 1).status_code == 409
    assert other.get(path).cache_control.no_store
    assert "Manage review" in other.get("/account/reviews").text
    assert "Manage review" not in person.get("/account/reviews").text
    page = visitor.get(f"/places/{branch}").text
    assert "&lt;script&gt;sample()" in page and "Limited feedback" in page
    assert "private_account" not in page and path.split("/")[-2] not in page
    data = summary(visitor, branch)
    assert data["count"] == 1 and data["average"] == 5
    assert set(data["reviews"][0]) == {"id", "body", "rating", "response"}
    assert "private_account" not in str(data) and path.split("/")[-2] not in str(data)


def test_rating_edit_report_hide_appeal_restore(app, branch, moderator):
    customer = owner_client(app)
    reporter = owner_client(app, "reporter")
    path = visit(app, branch)
    assert write(customer, path, 2).status_code == 302
    item = summary(reporter, branch)["reviews"][0]["id"]
    assert write(customer, visit(app, branch), 4).status_code == 302
    assert summary(reporter, branch)["average"] == 3
    assert write(customer, path, 5, "Updated feedback", 1).status_code == 302
    assert summary(reporter, branch)["average"] == 4.5
    report = f"/places/{branch}/reviews/{item}/report"
    case = f"/admin/feedback/{item}"
    assert post(reporter, report, reason="Private report").status_code == 302
    assert post(reporter, report, reason="Repeat").status_code == 409
    assert "Private report" not in customer.get(path).text
    assert "Private report" in moderator.get(case).text
    assert "Willow Vets" in moderator.get("/admin/feedback").text
    assert post(moderator, case, revision=3, action="hide", reason=" ").status_code == 400
    assert post(moderator, case, revision=2, action="hide", reason="Old form").status_code == 409
    assert post(moderator, case, revision=3, action="hide", reason="Remove details").status_code == 302
    data = summary(reporter, branch)
    assert data["average"] == 4 and data["count"] == 1
    assert "Updated feedback" not in reporter.get(f"/places/{branch}").text
    assert "Remove details" in customer.get(path).text
    assert write(customer, path, 1, "Corrected", 4).status_code == 302
    assert summary(reporter, branch)["count"] == 1
    assert post(reporter, path, action="appeal", reason="Forged", revision=5).status_code == 404
    assert post(customer, path, action="appeal", reason="Corrected details", revision=5).status_code == 302
    assert post(customer, path, action="appeal", reason="Repeat", revision=6).status_code == 409
    assert "Appeal pending" in moderator.get("/admin/feedback").text
    assert post(moderator, case, action="restore", reason="Corrected", revision=6).status_code == 302
    assert summary(reporter, branch)["average"] == 2.5
    assert "Corrected details" not in reporter.get(f"/places/{branch}").text
    with app.app_context():
        assert db.session.get(VisitReview, item).appeal == "accepted"
        assert [e.action for e in VisitReviewEvent.query.filter_by(review_id=item).order_by(VisitReviewEvent.revision)] == [
            "created", "edited", "report", "hide", "edited", "appeal", "restore",
        ]


@pytest.mark.parametrize("role", ["manager", "staff", "business", "former"])
def test_branch_roles_cannot_review_own_visits(app, branch, role):
    customer = owner_client(app)
    path = visit(app, branch)
    with app.app_context():
        if role == "business":
            db.session.add(BusinessOwner(business_id=db.session.get(Place, branch).business.id, owner_id=uid()))
        elif role == "former":
            db.session.add(AppointmentHistory(appointment_id=path.split("/")[-2], actor=f"team:{uid()}",
                                               action="completed", state="completed", starts_at=1700000000))
        else:
            model = BranchManager if role == "manager" else BranchStaff
            db.session.add(model(place_id=branch, owner_id=uid()))
        db.session.commit()
    assert write(customer, path).status_code == 403
    assert summary(customer, branch)["count"] == 0


def test_scoped_replies_response_moderation_and_suspension(app, branch, place_type, moderator):
    other = add_place(app, place_type, "Other", 31.2, 74)
    customer = owner_client(app, "private_visitor")
    manager = owner_client(app, "manager")
    assert write(customer, visit(app, branch, "private_visitor")).status_code == 302
    rid = summary(manager, branch)["reviews"][0]["id"]
    with app.app_context():
        db.session.add(BranchManager(place_id=branch, owner_id=uid("manager")))
        db.session.commit()
    url = f"/business/places/{branch}/feedback"
    other_url = f"/business/places/{other}/feedback"
    assert "private_visitor" not in manager.get(url).text
    payload = dict(review_id=rid, revision=1, response="Thanks for visiting")
    assert post(customer, url, **payload).status_code == 404
    assert post(manager, other_url, **payload).status_code == 404
    with app.app_context():
        db.session.add(BranchManager(place_id=other, owner_id=uid("manager")))
        db.session.commit()
    assert post(manager, other_url, **payload).status_code == 404
    assert post(manager, url, **payload).status_code == 302
    assert "Thanks for visiting" in customer.get(f"/places/{branch}").text
    case = f"/admin/feedback/{rid}"
    assert post(moderator, case, revision=2, action="hide_response", reason="Privacy").status_code == 302
    data = summary(customer, branch)
    assert data["reviews"][0]["response"] is None and data["average"] == 4
    assert post(manager, url, **dict(payload, revision=3)).status_code == 403
    with app.app_context():
        db.session.add(Suspension(place_id=branch))
        db.session.commit()
    assert customer.get(f"/api/places/{branch}/reviews").status_code == 404
    assert manager.get(url).status_code == 404


def test_moderation_access_conflicts_and_denied_appeal(app, branch, moderator):
    customer = owner_client(app)
    path = visit(app, branch)
    write(customer, path)
    rid = summary(customer, branch)["reviews"][0]["id"]
    case = f"/admin/feedback/{rid}"
    assert customer.get(case).status_code == 302
    assert customer.get("/admin/feedback").status_code == 302
    owner_client(app, "admin")
    with app.app_context():
        db.session.add(BranchStaff(place_id=branch, owner_id=uid("admin")))
        db.session.commit()
    assert moderator.get(case).status_code == 403
    assert post(moderator, case, action="hide", reason="Self", revision=1).status_code == 403
    with app.app_context():
        BranchStaff.query.delete()
        db.session.commit()
    assert post(moderator, case, action="hide", reason="Policy", revision=1).status_code == 302
    assert post(customer, path, action="appeal", reason="Reconsider", revision=2).status_code == 302
    assert post(moderator, case, action="uphold", reason="Original stands", revision=3).status_code == 302
    assert "Original stands" in customer.get(path).text
    assert post(customer, path, action="appeal", revision=4, reason="Repeat").status_code == 409
    assert summary(customer, branch)["average"] is None


def test_role_change_excludes_public_rating_and_blocks_edits(app, branch):
    author = owner_client(app)
    path = visit(app, branch)
    assert write(author, path).status_code == 302
    with app.app_context():
        db.session.add(BranchStaff(place_id=branch, owner_id=uid()))
        db.session.commit()
    assert summary(author, branch)["count"] == 0
    assert write(author, path, 5, "Staff edit", 1).status_code == 403
    assert author.get(f"/business/places/{branch}/feedback").status_code == 404


def test_public_pagination_and_low_sample_label(app, branch):
    person = owner_client(app)
    for n in range(11):
        assert write(person, visit(app, branch), 3, f"Visit {n}").status_code == 302
    data = summary(person, branch)
    assert data["count"] == 11 and data["average"] == 3 and not data["limited"]
    assert len(data["reviews"]) == 10 and data["more"]
    page = person.get(f"/api/places/{branch}/reviews?page=2").json
    assert len(page["reviews"]) == 1 and not page["more"]
    assert page["reviews"][0] not in data["reviews"]
    assert "Limited feedback" not in person.get(f"/places/{branch}").text


def test_owner_response_and_report_dismissal(app, branch, moderator):
    customer = owner_client(app)
    business = owner_client(app, "business_owner")
    path = visit(app, branch)
    write(customer, path)
    rid = summary(customer, branch)["reviews"][0]["id"]
    with app.app_context():
        db.session.add(BusinessOwner(business_id=db.session.get(Place, branch).business.id,
                                     owner_id=uid("business_owner")))
        db.session.commit()
    link = f"/business/places/{branch}/feedback"
    assert "Manage branch responses" in business.get(f"/places/{branch}").text
    assert "Manage branch responses" not in customer.get(f"/places/{branch}").text
    assert post(business, link, review_id=rid, response="Thank you", revision=1).status_code == 302
    assert post(business, link, review_id=rid, response="Updated response", revision=2).status_code == 302
    report = f"/places/{branch}/reviews/{rid}/report"
    assert post(customer, report, reason="Private concern").status_code == 302
    assert post(moderator, f"/admin/feedback/{rid}", action="dismiss", reason="Reviewed", revision=4).status_code == 302
    assert "No feedback to moderate" in moderator.get("/admin/feedback").text
    assert summary(customer, branch)["reviews"][0]["response"] == "Updated response"
    assert post(customer, report, reason="New issue").status_code == 302


def test_author_cannot_moderate_using_same_admin_login(app, branch, moderator):
    author = owner_client(app, "admin")
    path = visit(app, branch, "admin")
    write(author, path)
    rid = summary(author, branch)["reviews"][0]["id"]
    assert moderator.get(f"/admin/feedback/{rid}").status_code == 403
    assert post(moderator, f"/admin/feedback/{rid}", action="hide", reason="My own", revision=1).status_code == 403
