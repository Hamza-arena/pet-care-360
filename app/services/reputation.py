"""Eligibility, public rating totals and the private review decision log."""
from uuid import uuid4

from flask import abort
from sqlalchemy import func, select

from ..extensions import db
from ..models import (
    AdminUser, Appointment, AppointmentHistory, BranchManager, BranchStaff, BusinessOwner, Place,
    VisitReview, VisitReviewEvent, utcnow,
)
from .places import public_places
from .reviews import conflicting_reviewer, managed_by


def represents(place, owner_id):
    if managed_by(place.id, owner_id):
        return True
    return bool(place.business and BusinessOwner.query.filter_by(
        business_id=place.business.id, owner_id=owner_id,
    ).first())


def eligible_visits(place):
    """Use the same role exclusions when writing reviews and calculating ratings."""
    query = Appointment.query.filter(
        Appointment.place_id == place.id, Appointment.state == "completed",
        Appointment.mode.in_(("internal", "connected")),
        Appointment.starts_at <= int(utcnow().timestamp()),
    )
    for membership in (BranchStaff, BranchManager):
        query = query.filter(Appointment.owner_id.not_in(
            select(membership.owner_id).where(membership.place_id == place.id)
        ))
    if place.business:
        query = query.filter(Appointment.owner_id.not_in(
            select(BusinessOwner.owner_id).where(BusinessOwner.business_id == place.business.id)
        ))
    return query


def can_review(visit):
    if visit.state != "completed" or not public_places(require_pin=False).filter(Place.id == visit.place_id).first():
        return False
    if not eligible_visits(visit.place).filter(Appointment.id == visit.id).first():
        return False
    # A former staff member must not benefit from marking their own visit complete.
    actors = [f"team:{visit.owner_id}"]
    admins = AdminUser.query.filter(func.lower(AdminUser.username) == visit.owner.username)
    actors.extend(f"admin:{admin.id}" for admin in admins)
    return not AppointmentHistory.query.filter(
        AppointmentHistory.appointment_id == visit.id, AppointmentHistory.state == "completed",
        AppointmentHistory.actor.in_(actors),
    ).first()


def visible_reviews(place):
    ids = eligible_visits(place).with_entities(Appointment.id).statement
    return VisitReview.query.filter(VisitReview.hidden.is_(False), VisitReview.appointment_id.in_(ids))


def public_feedback(place, page):
    query = visible_reviews(place)
    count, average = query.with_entities(func.count(VisitReview.id), func.avg(VisitReview.rating)).one()
    if page < 1 or page > max(1, (count + 9) // 10):
        abort(404)
    rows = query.order_by(VisitReview.created_at.desc(), VisitReview.id).offset((page - 1) * 10).limit(10)
    return dict(
        count=count, average=round(float(average), 1) if count else None,
        limited=count < 5, page=page, more=count > page * 10,
        reviews=[dict(id=r.id, rating=r.rating, body=r.body,
                      response=None if r.response_hidden else r.response) for r in rows],
    )


def history(review):
    return VisitReviewEvent.query.filter_by(review_id=review.id).order_by(VisitReviewEvent.revision)


def check_moderator(admin, review):
    visit = review.appointment
    if (conflicting_reviewer(admin, place=visit.place)
            or admin.username.lower() == visit.owner.username):
        abort(403)


def require_text(form, field):
    value = form.get(field, "").strip()
    if not value or len(value) > 1500 or "\x00" in value:
        abort(400, "Enter between 1 and 1,500 characters.")
    return value


def check_version(review, form):
    if review.revision != form.get("revision", type=int):
        abort(409, "This review changed. Refresh before trying again.")


def save(review, action, note, *, owner=None, admin=None):
    # A unique revision and optimistic locking keep decisions and text in sync.
    review.revision += 1
    db.session.add(review)
    db.session.flush()
    db.session.add(VisitReviewEvent(
        review_id=review.id, revision=review.revision, action=action, note=note,
        rating=review.rating if action in ("created", "edited") else None,
        owner_id=owner.id if owner else None, admin_id=admin.id if admin else None,
    ))
    db.session.commit()


def write_review(visit, owner, review, form):
    if visit.owner_id != owner.id or not can_review(visit):
        abort(403)
    if review:
        check_version(review, form)
    elif form.get("revision") != "0":
        abort(409)
    if form.get("rating") not in {"1", "2", "3", "4", "5"}:
        abort(400, "Choose one to five stars.")
    action = "edited" if review else "created"
    review = review or VisitReview(id=uuid4().hex, appointment_id=visit.id, revision=0)
    review.rating = int(form["rating"])
    review.body = require_text(form, "body")
    save(review, action, review.body, owner=owner)


def moderate(review, admin, form):
    check_moderator(admin, review)
    check_version(review, form)
    action = form.get("action")
    reason = require_text(form, "reason")
    if action == "hide" and not review.hidden:
        review.hidden = True
        review.appeal = "none"
    elif action == "restore" and review.hidden:
        review.hidden = False
        review.appeal = "accepted" if review.appeal == "pending" else "none"
    elif action == "uphold" and review.hidden and review.appeal == "pending":
        review.appeal = "denied"
    elif action == "dismiss" and review.reported:
        pass
    elif action == "hide_response" and review.response and not review.response_hidden:
        review.response_hidden = True
    elif action == "restore_response" and review.response_hidden:
        review.response_hidden = False
    else:
        abort(409, "The selected decision is unavailable.")
    review.reported = False
    save(review, action, reason, admin=admin)
