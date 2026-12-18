"""Public visit feedback, private author tools and administrator moderation."""
from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from .auth import admin_required, current_admin
from .extensions import db
from .models import Appointment, Place, VisitReview, VisitReviewEvent
from .owners import owner_required
from .services import reputation as service
from .services.places import public_places


reputation_bp = Blueprint("reputation", __name__)


@reputation_bp.after_request
def no_store(response):
    response.cache_control.no_store = True
    return response


@reputation_bp.errorhandler(409)
@reputation_bp.errorhandler(StaleDataError)
@reputation_bp.errorhandler(IntegrityError)
def conflict(error):
    db.session.rollback()
    return render_template("reputation/conflict.html"), 409


def public_branch(place_id):
    return public_places(require_pin=False).filter(Place.id == place_id).first_or_404()


@reputation_bp.get("/api/places/<int:place_id>/reviews")
def listing(place_id):
    return jsonify(service.public_feedback(public_branch(place_id), request.args.get("page", 1, type=int)))


@reputation_bp.get("/account/reviews")
@owner_required
def mine():
    rows = VisitReview.query.join(Appointment).filter(Appointment.owner_id == g.owner.id).order_by(
        VisitReview.created_at.desc()
    ).paginate(per_page=15)
    return render_template("reputation/mine.html", rows=rows)


@reputation_bp.route("/account/appointments/<reference>/review", methods=["GET", "POST"])
@owner_required
def author(reference):
    visit = Appointment.query.filter_by(id=reference, owner_id=g.owner.id).first_or_404()
    review = VisitReview.query.filter_by(appointment_id=visit.id).first()
    if request.method == "POST":
        if request.form.get("action") == "appeal":
            if not review or not review.hidden or review.appeal != "none":
                abort(409)
            service.check_version(review, request.form)
            review.appeal = "pending"
            service.save(review, "appeal", service.require_text(request.form, "reason"), owner=g.owner)
            flash("Appeal sent for review.", "success")
        else:
            service.write_review(visit, g.owner, review, request.form)
            flash("Review saved.", "success")
        return redirect(url_for("reputation.author", reference=reference))
    eligible = service.can_review(visit)
    if not eligible and not review:
        abort(403)
    events = service.history(review).filter(VisitReviewEvent.action.in_(
        ("created", "edited", "hide", "appeal", "uphold", "restore")
    )).all() if review else []
    return render_template("reputation/author.html", visit=visit, review=review,
                           events=events, eligible=eligible)


@reputation_bp.post("/places/<int:place_id>/reviews/<review_id>/report")
@owner_required
def report(place_id, review_id):
    place = public_branch(place_id)
    review = service.visible_reviews(place).filter_by(id=review_id).first_or_404()
    if review.reported:
        last = VisitReviewEvent.query.filter(
            VisitReviewEvent.review_id == review.id, VisitReviewEvent.admin_id.isnot(None)
        ).order_by(VisitReviewEvent.revision.desc()).first()
        if service.history(review).filter_by(owner_id=g.owner.id, action="report").filter(
            VisitReviewEvent.revision > (last.revision if last else 0)
        ).first():
            abort(409)
    review.reported = True
    service.save(review, "report", service.require_text(request.form, "reason"), owner=g.owner)
    flash("Report sent to moderation.", "success")
    return redirect(url_for("public.place_detail", place_id=place_id, _anchor="visitor-reviews"))


@reputation_bp.route("/business/places/<int:place_id>/feedback", methods=["GET", "POST"])
@owner_required
def responses(place_id):
    place = public_branch(place_id)
    if not service.represents(place, g.owner.id):
        abort(404)
    reviews = service.visible_reviews(place)
    if request.method == "POST":
        review = reviews.filter_by(id=request.form.get("review_id")).first_or_404()
        service.check_version(review, request.form)
        if review.response_hidden or review.appointment.owner_id == g.owner.id:
            abort(403)
        review.response = service.require_text(request.form, "response")
        service.save(review, "response", review.response, owner=g.owner)
        flash("Branch response saved.", "success")
        return redirect(url_for("reputation.responses", place_id=place.id))
    rows = reviews.order_by(VisitReview.created_at.desc()).paginate(per_page=10)
    return render_template("reputation/responses.html", place=place, rows=rows)


@reputation_bp.get("/admin/feedback")
@admin_required
def queue():
    query = VisitReview.query
    show_all = request.args.get("scope") == "all"
    if not show_all:
        query = query.filter(or_(VisitReview.reported.is_(True), VisitReview.appeal == "pending"))
    rows = query.order_by(VisitReview.created_at.desc()).paginate(per_page=20)
    return render_template("reputation/queue.html", rows=rows, show_all=show_all)


@reputation_bp.route("/admin/feedback/<review_id>", methods=["GET", "POST"])
@admin_required
def moderate(review_id):
    review = db.get_or_404(VisitReview, review_id)
    admin = current_admin()
    service.check_moderator(admin, review)
    if request.method == "POST":
        service.moderate(review, admin, request.form)
        flash("Decision recorded.", "success")
        return redirect(url_for("reputation.moderate", review_id=review.id))
    return render_template("reputation/moderate.html", review=review, events=service.history(review).all())
