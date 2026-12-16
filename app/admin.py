from flask import Blueprint, flash, redirect, render_template, url_for

from .auth import admin_required
from .extensions import db
from .forms import PlaceForm, PlaceTypeEditForm, PlaceTypeForm
from .models import Place, PlaceType


admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _place_form():
    form = PlaceForm()
    form.set_type_choices()
    return form


@admin_bp.get("/place-types")
@admin_required
def place_types():
    rows = PlaceType.query.order_by(PlaceType.label.asc()).all()
    return render_template("admin/place_types.html", place_types=rows)


@admin_bp.route("/place-types/new", methods=["GET", "POST"])
@admin_required
def new_place_type():
    form = PlaceTypeForm()
    if form.validate_on_submit():
        key = form.key.data.strip().lower()
        if PlaceType.query.filter_by(key=key).first():
            form.key.errors.append("That key already exists.")
        else:
            db.session.add(PlaceType(key=key, label=form.label.data.strip()))
            db.session.commit()
            flash("Place type created. You can now register a place.", "success")
            return redirect(url_for("admin.new_place"))
    return render_template("admin/place_type_form.html", form=form)


@admin_bp.route("/place-types/<int:place_type_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_place_type(place_type_id):
    place_type = db.get_or_404(PlaceType, place_type_id)
    form = PlaceTypeEditForm()
    if form.validate_on_submit():
        place_type.label = form.label.data.strip()
        db.session.commit()
        flash("Place type label updated.", "success")
        return redirect(url_for("admin.place_types"))
    if not form.is_submitted():
        form.label.data = place_type.label
    return render_template("admin/place_type_edit.html", form=form, place_type=place_type)


@admin_bp.get("/places")
@admin_required
def places():
    rows = Place.query.order_by(Place.name.asc()).all()
    return render_template("admin/places.html", places=rows)


@admin_bp.route("/places/new", methods=["GET", "POST"])
@admin_required
def new_place():
    form = _place_form()
    if not form.place_type_id.choices:
        return render_template("admin/no_place_types.html")
    if form.validate_on_submit():
        place = Place(
            name=form.name.data.strip(),
            place_type_id=form.place_type_id.data,
            latitude=form.latitude.data,
            longitude=form.longitude.data,
            address=(form.address.data or "").strip() or None,
            city=(form.city.data or "").strip() or None,
            phone=(form.phone.data or "").strip() or None,
            whatsapp=(form.whatsapp.data or "").strip() or None,
            booking_url=(form.booking_url.data or "").strip() or None,
            opening_hours=(form.opening_hours.data or "").strip() or None,
            is_active=form.is_active.data,
            is_public=form.is_public.data,
            bookable=form.bookable.data,
        )
        try:
            place.validate()
            db.session.add(place)
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            form.name.errors.append(str(exc))
            return render_template("admin/place_form.html", form=form, place=None)
        flash("Place registered successfully.", "success")
        return redirect(url_for("admin.places"))
    return render_template("admin/place_form.html", form=form, place=None)


@admin_bp.route("/places/<int:place_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_place(place_id):
    place = db.get_or_404(Place, place_id)
    form = _place_form()
    if form.is_submitted() and form.validate_on_submit():
        form.populate_obj(place)
        for attr in ("name", "address", "city", "phone", "whatsapp", "booking_url", "opening_hours"):
            value = getattr(form, attr).data
            setattr(place, attr, value.strip() if isinstance(value, str) and value.strip() else None)
        try:
            place.validate()
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            form.name.errors.append(str(exc))
            return render_template("admin/place_form.html", form=form, place=place)
        flash("Place updated successfully.", "success")
        return redirect(url_for("admin.places"))
    if not form.is_submitted():
        form.name.data = place.name
        form.place_type_id.data = place.place_type_id
        form.latitude.data = place.latitude
        form.longitude.data = place.longitude
        form.address.data = place.address
        form.city.data = place.city
        form.phone.data = place.phone
        form.whatsapp.data = place.whatsapp
        form.booking_url.data = place.booking_url
        form.opening_hours.data = place.opening_hours
        form.is_active.data = place.is_active
        form.is_public.data = place.is_public
        form.bookable.data = place.bookable
    return render_template("admin/place_form.html", form=form, place=place)


@admin_bp.post("/places/<int:place_id>/deactivate")
@admin_required
def deactivate_place(place_id):
    place = db.get_or_404(Place, place_id)
    place.is_active = False
    db.session.commit()
    flash("Place deactivated. It will no longer be available for public discovery.", "success")
    return redirect(url_for("admin.places"))
