"""Browser measurements, scoped reports and sandbox plan management."""
from datetime import datetime, timezone

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from .auth import admin_required, current_admin
from .extensions import db
from .models import Business, BusinessOwner, PetOwner, Place, SandboxSubscription, utcnow
from .owners import owner_required
from .services import metrics
from .services.places import public_places
from .services.reviews import can_edit, conflicting_reviewer


analytics_bp = Blueprint("analytics", __name__)


@analytics_bp.before_app_request
def metric_size_limit():
    if request.endpoint == "analytics.events":
        request.max_content_length = 16384


@analytics_bp.after_request
def no_store(response):
    response.cache_control.no_store = True
    return response


@analytics_bp.post("/api/metrics")
def events():
    if not request.is_json:
        abort(415)
    if current_admin():
        return "", 204
    limiter = current_app.extensions["metrics_limiter"]
    key = request.remote_addr
    if not limiter.allowed(key):
        abort(429)
    limiter.record_failure(key)
    try:
        metrics.capture(request.get_json())
    except ValueError:
        abort(400)
    return "", 204


@analytics_bp.get("/business/<int:business_id>/analytics")
@owner_required
def business_report(business_id):
    membership = BusinessOwner.query.filter_by(business_id=business_id, owner_id=g.owner.id).first_or_404()
    return dashboard(membership.business)


@analytics_bp.get("/business/places/<int:place_id>/analytics")
@owner_required
def branch_report(place_id):
    place = db.get_or_404(Place, place_id)
    if not place.business:
        abort(404)
    owns_business = BusinessOwner.query.filter_by(business_id=place.business.id, owner_id=g.owner.id).first()
    if not owns_business and not can_edit(place.id, g.owner.id):
        abort(404)
    return dashboard(place.business, place, bool(owns_business))


def dashboard(business, place=None, owner=True):
    plan = db.session.get(SandboxSubscription, business.id)
    plus = metrics.active(plan, int(utcnow().timestamp()))
    periods = (7, 30, 90) if plus else (7,)
    days = request.args.get("days", "7")
    if days not in ("7", "30", "90"):
        abort(400)
    if int(days) not in periods:
        abort(403)
    branches = [place] if place else sorted(business.branches, key=lambda p: (p.name, p.id))
    numbers = metrics.report(business.id, [branch.id for branch in branches], int(days))
    return render_template(
        "analytics/dashboard.html", business=business, place=place, owner=owner, branches=branches,
        periods=periods, days=int(days), plus=plus, labels=metrics.LABELS, **numbers,
    )


@analytics_bp.route("/admin/businesses/<int:business_id>/plan", methods=["GET", "POST"])
@admin_required
def plan(business_id):
    business = db.get_or_404(Business, business_id)
    admin = current_admin()
    own_business = BusinessOwner.query.join(PetOwner, PetOwner.id == BusinessOwner.owner_id).filter(
        BusinessOwner.business_id == business_id, PetOwner.username == admin.username.lower()
    ).first()
    if own_business or any(conflicting_reviewer(admin, place=p) for p in business.branches):
        abort(403)
    now = int(utcnow().timestamp())
    subscription = db.session.get(SandboxSubscription, business_id)
    eligible = public_places().filter(Place.business.has(Business.id == business_id)).order_by(Place.name).all()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "activate":
            if metrics.active(subscription, now):
                abort(409)
            if subscription is None:
                subscription = SandboxSubscription(business_id=business_id)
                db.session.add(subscription)
            subscription.starts_at = now
            subscription.expires_at = now + 30 * 86400
            subscription.cancelled = False
            subscription.sponsored_place_id = None
        elif action == "cancel" and subscription:
            subscription.cancelled = True
            subscription.sponsored_place_id = None
        elif action == "placement" and metrics.active(subscription, now):
            if not metrics.sponsorship_enabled():
                abort(403)
            value = request.form.get("place_id")
            if value != "" and value not in {str(p.id) for p in eligible}:
                abort(400)
            subscription.sponsored_place_id = int(value) if value else None
        else:
            abort(400)
        subscription.admin_id = admin.id
        db.session.commit()
        flash("Sandbox plan saved. No payment was taken.", "success")
        return redirect(url_for("analytics.plan", business_id=business_id))
    return render_template(
        "analytics/plan.html", business=business, subscription=subscription, eligible=eligible,
        plus=metrics.active(subscription, now), enabled=metrics.sponsorship_enabled(),
        expiry=datetime.fromtimestamp(subscription.expires_at, timezone.utc) if subscription else None,
    )
