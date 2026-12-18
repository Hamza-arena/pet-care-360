"""Appointment pages for owners, branch teams and administrators."""
from uuid import uuid4

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from sqlalchemy.exc import IntegrityError

from .auth import admin_required, current_admin
from .extensions import db
from .models import Appointment, AppointmentHistory, BookingSlot, Place, Suspension
from .owners import owner_required
from .services import booking, clinic
from .services.reputation import can_review
from .services.reviews import can_edit, conflicting_reviewer, event, managed_by


bookings_bp = Blueprint("bookings", __name__)


@bookings_bp.after_request
def private(response):
    response.cache_control.no_store = True
    return response


@bookings_bp.context_processor
def helpers():
    return dict(request_key=lambda: uuid4().hex, now=booking.now(), zone_for=booking.branch_zone)


@bookings_bp.errorhandler(booking.Conflict)
@bookings_bp.errorhandler(IntegrityError)
def conflict(error):
    db.session.rollback()
    message = str(error) if isinstance(error, booking.Conflict) else "That time or request has already been recorded."
    return render_template("bookings/conflict.html", message=message), 409


@bookings_bp.route("/admin/places/<int:place_id>/bookings", methods=["GET", "POST"])
@admin_required
def settings(place_id):
    place = db.get_or_404(Place, place_id)
    admin = current_admin()
    if conflicting_reviewer(admin, place=place):
        abort(403)
    return branch_page(place, admin=admin, manage=True)


@bookings_bp.route("/business/places/<int:place_id>/bookings", methods=["GET", "POST"])
@owner_required
def team(place_id):
    if not can_edit(place_id, g.owner.id) or db.session.get(Suspension, place_id):
        abort(404)
    return branch_page(db.get_or_404(Place, place_id), manage=managed_by(place_id, g.owner.id))


def branch_page(place, *, manage, admin=None):
    zone = booking.branch_zone(place.id)
    if request.method == "POST":
        form = request.form
        action = form.get("action")
        if action == "mode" and admin:
            booking.set_mode(place, form.get("mode"))
            reason = form["mode"]
        elif action in ("slot", "remove") and manage:
            if action == "remove":
                start, capacity = form.get("start", type=int), 0
            else:
                start = booking.parse_local(form.get("local_start", ""), zone)
                capacity = form.get("capacity", type=int)
                if not capacity:
                    raise booking.Conflict("Enter a capacity between 1 and 50.")
            booking.edit_slot(place.id, start, capacity)
            reason = f"UTC {start}, capacity {capacity}"
        elif action in ("completed", "no_show", "cancel"):
            booking.submit(place.id, None if admin else g.owner.id, form.get("key"), action, team=True, admin=admin,
                           reference=form.get("reference"), revision=form.get("revision", type=int))
            return redirect(url_for(request.endpoint, place_id=place.id))
        else:
            abort(403)
        event("booking_" + action, reason, place=place, admin=admin, owner=None if admin else g.owner)
        db.session.commit()
        flash("Booking settings saved.", "success")
        return redirect(url_for(request.endpoint, place_id=place.id))
    mode = booking.mode_for(place)
    slots = BookingSlot.query.filter(
        BookingSlot.place_id == place.id, BookingSlot.starts_at > booking.now()
    ).order_by(BookingSlot.starts_at).all() if mode == "internal" else []
    appointments = Appointment.query.filter_by(place_id=place.id)
    if admin:
        appointments = appointments.filter_by(mode="internal", state="confirmed")
    visits = appointments.order_by(Appointment.starts_at.desc()).all()
    return render_template(
        "bookings/branch.html", place=place, admin=admin, manage=manage, mode=mode,
        modes=booking.MODES, slots=slots, visits=visits, zone=zone, wired=bool(clinic.adapter(place.id)),
    )


@bookings_bp.route("/places/<int:place_id>/book", methods=["GET", "POST"])
@owner_required
def book(place_id):
    place = db.get_or_404(Place, place_id)
    mode = booking.mode_for(place)
    if not booking.visible(place_id) or mode not in ("internal", "connected"):
        abort(404)
    if request.method == "POST":
        ref = booking.submit(place_id, g.owner.id, request.form.get("key"), "book",
                             start=request.form.get("start", type=int))
        return redirect(url_for("bookings.detail", reference=ref))
    return render_template("bookings/book.html", place=place, mode=mode,
                           starts=booking.choices(place_id, mode), zone=booking.branch_zone(place_id))


@bookings_bp.get("/account/appointments")
@owner_required
def appointments():
    rows = Appointment.query.filter_by(owner_id=g.owner.id).order_by(Appointment.starts_at.desc()).all()
    return render_template("bookings/list.html", visits=rows)


@bookings_bp.route("/account/appointments/<reference>", methods=["GET", "POST"])
@owner_required
def detail(reference):
    row = Appointment.query.filter_by(id=reference, owner_id=g.owner.id).first_or_404()
    if request.method == "POST":
        form = request.form
        action = form.get("action")
        if action == "sync" and row.mode == "connected":
            changed = clinic.reconcile(reference)
            if not changed:
                flash("No new clinic update. Your last recorded status is shown.", "info")
        else:
            booking.submit(row.place_id, g.owner.id, form.get("key"), action, reference=reference,
                           revision=form.get("revision", type=int), start=form.get("start", type=int))
        return redirect(url_for("bookings.detail", reference=reference))
    editable = row.state == "confirmed" and row.starts_at > booking.now()
    starts = []
    if editable and booking.visible(row.place_id):
        starts = booking.choices(row.place_id, row.mode)
        if starts is not None:
            starts = [time for time in starts if time != row.starts_at]
    history = AppointmentHistory.query.filter_by(appointment_id=row.id).order_by(AppointmentHistory.id).all()
    return render_template("bookings/detail.html", row=row, starts=starts, editable=editable,
                           reviewable=can_review(row),
                           history=history, zone=booking.branch_zone(row.place_id))
