"""Guest emergency discovery and authorized availability updates."""
from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from .auth import admin_required, current_admin
from .extensions import db
from .models import BranchAvailability, Place, Species, Suspension, utcnow
from .owners import owner_required
from .services.availability import (
    DAYS, availability, clear_confirmation, display_hours, emergency_contacts,
    freshness, local_time, read_schedule,
)
from .services.geocoding import (
    GeocoderProviderError, GeocoderThrottled, InvalidGeocoderQuery, geocoding_service,
)
from .services.places import public_places
from .services.reviews import conflicting_reviewer, event, managed_by


availability_bp = Blueprint("availability", __name__)
availability_bp.add_app_template_filter(local_time, "branch_time")
availability_bp.add_app_template_filter(display_hours, "display_hours")


@availability_bp.after_request
def prevent_caching(response):
    response.cache_control.no_store = True
    return response


def animal_labels():
    return {row.key: row.label for row in Species.query.order_by(Species.label)}


@availability_bp.get("/api/places/<int:place_id>/availability")
def public_status(place_id):
    public_places(require_pin=False).filter(Place.id == place_id).first_or_404()
    return jsonify(availability(db.session.get(BranchAvailability, place_id), utcnow()))


@availability_bp.route("/emergency", methods=["GET", "POST"])
def emergency():
    form = request.form
    labels = animal_labels()
    animal = form.get("animal", "")
    area = form.get("area", "").strip()
    radius = form.get("radius", "5")
    choices, groups, error = [], None, None
    if animal and animal not in labels or radius not in ("5", "10", "20"):
        abort(400)
    lat, lng = form.get("lat"), form.get("lng")
    if request.method == "POST":
        if form.get("action") == "area":
            try:
                choices, _ = geocoding_service().search(area)
                if not choices:
                    error = "No matching area. Try a nearby landmark or use GPS."
            except InvalidGeocoderQuery as exc:
                error = str(exc)
            except (GeocoderProviderError, GeocoderThrottled):
                error = "Area search is unavailable. Use GPS or enter coordinates below."
        else:
            if form.get("action") == "pin":
                area = ""
            try:
                groups = emergency_contacts(lat, lng, radius, animal, utcnow())
            except ValueError:
                error = "Enter valid latitude and longitude or select a location."
    return render_template(
        "public/emergency.html", labels=labels, animal=animal, area=area, radius=radius,
        wider={"5": "10", "10": "20"}.get(radius), choices=choices, error=error,
        groups=groups, lat=lat, lng=lng,
    )


@availability_bp.route("/admin/places/<int:place_id>/availability", methods=["GET", "POST"])
@admin_required
def configure(place_id):
    place = db.get_or_404(Place, place_id)
    if conflicting_reviewer(current_admin(), place=place):
        abort(403)
    return manage(place, current_admin())


@availability_bp.route("/business/places/<int:place_id>/availability", methods=["GET", "POST"])
@owner_required
def manager(place_id):
    if not managed_by(place_id, g.owner.id):
        abort(404)
    return manage(db.get_or_404(Place, place_id), None)


def manage(place, admin):
    labels = animal_labels()
    query = BranchAvailability.query.filter_by(place_id=place.id)
    if request.method == "POST":
        query = query.with_for_update()
    record = query.first()
    ready = public_places().filter(Place.id == place.id).first() is not None
    if not admin and db.session.get(Suspension, place.id):
        abort(403)
    error = None
    form = request.form
    if request.method == "POST":
        action = form.get("action")
        if action == "settings":
            if not admin:
                abort(403)
            keys = sorted(set(form.getlist("animal")))
            capable = form.get("capable") == "yes"
            try:
                zone, weekly, special = read_schedule(form)
                if capable and (not keys or not set(keys).issubset(labels)):
                    raise ValueError("Select the animals this emergency service supports.")
                if not capable:
                    keys = []
            except ValueError as exc:
                error = str(exc)
            else:
                if not record:
                    record = BranchAvailability(place_id=place.id)
                    db.session.add(record)
                if record.animals != keys or record.emergency_capable != capable:
                    clear_confirmation(record)
                record.zone, record.weekly, record.special = zone, weekly, special
                record.emergency_capable, record.animals = capable, keys
                event("availability_settings", "Schedule and emergency scope updated", place=place, admin=admin)
        elif action in ("available", "unavailable", "clear"):
            if not record or not record.emergency_capable or not record.animals or not ready:
                abort(409, "A published emergency service is required.")
            if action == "clear":
                clear_confirmation(record)
            else:
                if not freshness():
                    abort(409, "Confirmations are disabled.")
                record.accepting = action == "available"
                record.source = "Admin phone check" if admin else "Branch manager"
                record.confirmed_at = int(utcnow().timestamp())
                record.expires_at = record.confirmed_at + freshness()
            event("emergency_" + action, record.source or "Confirmation withdrawn",
                  place=place, admin=admin, owner=None if admin else g.owner)
        else:
            abort(400)
        if not error:
            db.session.commit()
            flash("Availability updated.", "success")
            return redirect(url_for(request.endpoint, place_id=place.id))
    return render_template(
        "availability.html", place=place, admin=admin, record=record, days=DAYS, labels=labels,
        ready=ready, window=freshness() // 60, status=availability(record, utcnow()), error=error,
    ), 422 if error else 200
