from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from .auth import admin_required, current_admin
from .extensions import db
from .forms import BusinessForm, DirectoryForm, PlaceForm, PlaceTypeEditForm, PlaceTypeForm, category_choices
from .models import (
    BranchManager, Business, Category, DistinctBranches, Offering, Place, PlaceType,
    Service, Species, Suspension,
)
from .models import ArrivalGuide
from .services.arrival import checked_fields, location_digest, published_guide
from .services.reviews import conflicting_reviewer, event
from .services.availability import invalidate
from .services.directory import duplicate_candidates


admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/places/<int:place_id>/arrival", methods=["GET", "POST"])
@admin_required
def arrival(place_id):
    place = db.get_or_404(Place, place_id)
    admin = current_admin()
    if conflicting_reviewer(admin, place=place):
        abort(403)
    guide = db.session.get(ArrivalGuide, place.id)
    error = None
    if request.method == "POST":
        if request.form.get("action") == "withdraw":
            if not guide:
                abort(404)
            db.session.delete(guide)
            event("arrival_withdrawn", "Arrival guidance withdrawn", place=place, admin=admin)
        else:
            try:
                fields = checked_fields(request.form, place)
            except ValueError as exc:
                error = str(exc)
            else:
                db.session.merge(ArrivalGuide(place_id=place.id, verified_by=admin.id, **fields))
                event("arrival_verified", "Arrival guidance verified", place=place, admin=admin)
        if not error:
            db.session.commit()
            flash("Arrival guidance updated.", "success")
            return redirect(url_for("admin.arrival", place_id=place.id))
    return render_template("admin/arrival.html", place=place, guide=guide, error=error,
                           location=location_digest(place), active=published_guide(place)), 400 if error else 200


@admin_bp.route("/directory", methods=["GET", "POST"])
@admin_required
def directory():
    form = DirectoryForm()
    form.kind.choices = [("category", "Categories"), ("service", "Services"), ("species", "Animal types")]
    models = {"category": Category, "service": Service, "species": Species}
    if form.validate_on_submit():
        model = models[form.kind.data]
        db.session.add(model(key=form.key.data, label=form.label.data.strip()))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            form.key.errors.append("This key already exists in the selected group.")
        else:
            flash("Directory updated.", "success")
            return redirect(url_for("admin.directory"))
    catalog = {key: model.query.order_by(model.label).all() for key, model in models.items()}
    return render_template(
        "admin/directory.html", form=form, catalog=catalog,
        businesses=Business.query.options(selectinload(Business.branches)).order_by(Business.name, Business.id).all(),
        candidates=duplicate_candidates(),
    )


@admin_bp.route("/businesses/<int:business_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_business(business_id):
    business = db.get_or_404(Business, business_id)
    if any(conflicting_reviewer(current_admin(), place=p) for p in business.branches):
        abort(403)
    form = BusinessForm(obj=business)
    if form.validate_on_submit():
        business.name = form.name.data.strip()
        db.session.commit()
        flash("Business name updated. Branch names are unchanged.", "success")
        return redirect(url_for("admin.directory"))
    return render_template("admin/business.html", form=form, business=business)


@admin_bp.post("/categories/<int:category_id>/visibility")
@admin_required
def category_visibility(category_id):
    category = db.get_or_404(Category, category_id)
    if request.form.get("visibility") not in ("show", "hide"):
        abort(400)
    category.is_active = request.form["visibility"] == "show"
    db.session.commit()
    return redirect(url_for("admin.directory"))


@admin_bp.post("/directory/distinct/<int:first>/<int:second>")
@admin_required
def mark_distinct(first, second):
    if first >= second:
        abort(400)
    db.get_or_404(Place, first)
    db.get_or_404(Place, second)
    db.session.merge(DistinctBranches(first_id=first, second_id=second))
    db.session.commit()
    return redirect(url_for("admin.directory", _anchor="review"))


def _place_form(place=None):
    form = PlaceForm()
    form.set_type_choices()
    if place and place.place_type_id not in dict(form.place_type_id.choices):
        form.place_type_id.choices.append((place.place_type_id, place.place_type.label + " (hidden)"))
    if not form.is_submitted():
        if place:
            form.business_id.data = place.business.id if place.business else 0
            form.offerings.data = [f"{o.service_id}:{o.species_id}" for o in place.offerings]
        elif request.args.get("business_id", type=int) in dict(form.business_id.choices):
            form.business_id.data = request.args.get("business_id", type=int)
    return form


def _assign_directory(place, form):
    if place.id and db.session.get(BranchManager, place.id) and "business_id" in request.form:
        if not place.business or form.business_id.data != place.business.id:
            raise ValueError("Managed branches cannot be transferred through directory edits.")
    if "business_id" in request.form or not place.business:
        if form.business_id.data:
            place.business = db.get_or_404(Business, form.business_id.data)
        else:
            name = (form.business_name.data or "").strip() or place.name
            place.business = Business(name=name)
    # Older clients omit both fields. Only a submitted matrix may clear all rows.
    if "offerings" in request.form or "offerings_present" in request.form:
        pairs = {tuple(map(int, value.split(":"))) for value in form.offerings.data or []}
        existing = {(item.service_id, item.species_id): item for item in place.offerings}
        place.offerings = [
            existing.get((s, a)) or Offering(service_id=s, species_id=a)
            for s, a in sorted(pairs)
        ]


@admin_bp.get("/place-types")
@admin_required
def place_types():
    rows = PlaceType.query.order_by(PlaceType.label.asc()).all()
    return render_template("admin/place_types.html", place_types=rows)


@admin_bp.route("/place-types/new", methods=["GET", "POST"])
@admin_required
def new_place_type():
    form = PlaceTypeForm()
    form.category_id.choices = category_choices()
    if form.validate_on_submit():
        key = form.key.data.strip().lower()
        if PlaceType.query.filter_by(key=key).first():
            form.key.errors.append("That key already exists.")
        else:
            parent = db.session.get(Category, form.category_id.data) if form.category_id.data else None
            db.session.add(PlaceType(key=key, label=form.label.data.strip(), category=parent))
            db.session.commit()
            flash("Place type created. You can now register a place.", "success")
            return redirect(url_for("admin.new_place"))
    return render_template("admin/place_type_form.html", form=form)


@admin_bp.route("/place-types/<int:place_type_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_place_type(place_type_id):
    place_type = db.get_or_404(PlaceType, place_type_id)
    form = PlaceTypeEditForm()
    form.category_id.choices = category_choices()
    if form.validate_on_submit():
        place_type.label = form.label.data.strip()
        if "category_id" in request.form:
            place_type.category = db.session.get(Category, form.category_id.data) if form.category_id.data else None
        db.session.commit()
        flash("Place type label updated.", "success")
        return redirect(url_for("admin.place_types"))
    if not form.is_submitted():
        form.label.data = place_type.label
        form.category_id.data = place_type.category.id if place_type.category else 0
    return render_template("admin/place_type_edit.html", form=form, place_type=place_type)


@admin_bp.get("/places")
@admin_required
def places():
    rows = Place.query.options(selectinload(Place.business), selectinload(Place.place_type).selectinload(PlaceType.category)).order_by(Place.name.asc()).all()
    return render_template("admin/places.html", places=rows, suspended={s.place_id for s in Suspension.query})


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
            _assign_directory(place, form)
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
    if conflicting_reviewer(current_admin(), place=place):
        abort(403)
    form = _place_form(place)
    managed = db.session.get(BranchManager, place.id) is not None
    if form.is_submitted() and form.validate_on_submit():
        if not managed:
            place.is_public = form.is_public.data
        with db.session.no_autoflush:
            invalidate(place.id)
        for attr in ("place_type_id", "latitude", "longitude", "is_active", "bookable"):
            setattr(place, attr, getattr(form, attr).data)
        for attr in ("name", "address", "city", "phone", "whatsapp", "booking_url", "opening_hours"):
            value = getattr(form, attr).data
            setattr(place, attr, value.strip() if isinstance(value, str) and value.strip() else None)
        try:
            place.validate()
            with db.session.no_autoflush:
                _assign_directory(place, form)
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            form.name.errors.append(str(exc))
            return render_template("admin/place_form.html", form=form, place=place, managed=managed)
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
    return render_template("admin/place_form.html", form=form, place=place, managed=managed)


@admin_bp.post("/places/<int:place_id>/deactivate")
@admin_required
def deactivate_place(place_id):
    place = db.get_or_404(Place, place_id)
    if conflicting_reviewer(current_admin(), place=place):
        abort(403)
    invalidate(place.id)
    place.is_active = False
    db.session.commit()
    flash("Place deactivated. It will no longer be available for public discovery.", "success")
    return redirect(url_for("admin.places"))
