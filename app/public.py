import re
from urllib.parse import urlparse

from flask import Blueprint, abort, jsonify, render_template, request

from sqlalchemy.orm import selectinload

from .extensions import db
from .models import BookingPolicy, BranchAvailability, BranchManager, Business, Category, Favorite, Place, PlaceType, Service, Species, utcnow
from .services.availability import DAYS, availability
from .services.booking import bookable
from .services.arrival import published_guide
from .services.discovery import AREAS
from .services.reputation import public_feedback, represents
from .owners import current_owner
from .services.places import haversine_km, public_places


public_bp = Blueprint("public", __name__)


@public_bp.get("/find-care")
def find_care():
    types = PlaceType.query.filter(PlaceType.public_filter()).options(
        selectinload(PlaceType.category)
    ).all()
    page = render_template(
        "public/find_care.html",
        search_areas=AREAS,
        categories=Category.query.filter_by(is_active=True).order_by(Category.label).all(),
        type_categories={t.key: t.category.key for t in types if t.category},
        services=Service.query.order_by(Service.label).all(),
        species=Species.query.order_by(Species.label).all(),
    )
    return page, 200, {"Cache-Control": "no-store"}


@public_bp.get("/places/<int:place_id>")
def place_detail(place_id):
    place = public_places(require_pin=False).filter(Place.id == place_id).first()
    if place is None:
        abort(404)
    branches = []
    if place.business:
        branches = public_places(require_pin=False).filter(
            Place.business.has(Business.id == place.business.id), Place.id != place.id,
        ).order_by(Place.name, Place.id).all()
    offerings = {}
    for item in sorted(place.offerings, key=lambda o: (o.service.label, o.species.label)):
        offerings.setdefault(item.service.label, []).append(item.species.label)
    distance_km = None
    try:
        lat = float(request.args["lat"])
        lng = float(request.args["lng"])
        distance_km = round(haversine_km(lat, lng, place.latitude, place.longitude), 1)
    except (KeyError, TypeError, ValueError):
        pass

    policy = db.session.get(BookingPolicy, place.id)
    mode = policy.mode if policy else ("external" if place.booking_url else "contact")
    booking_url = place.booking_url if mode == "external" else None
    if request.accept_mimetypes.best == "application/json":
        return jsonify(
            id=place.id,
            name=place.name,
            type=place.place_type.key,
            type_label=place.place_type.label,
            address=place.address,
            city=place.city,
            phone=place.phone,
            whatsapp=place.whatsapp,
            opening_hours=place.opening_hours,
            bookable=bookable(place, policy.mode if policy else None),
            booking_url=booking_url,
            distance_km=distance_km,
        )

    if booking_url:
        parsed = urlparse(booking_url)
        if parsed.scheme != "https" or not parsed.netloc:
            booking_url = None
    whatsapp_url = None
    if place.whatsapp:
        phone_digits = re.sub(r"\D", "", place.whatsapp)
        if phone_digits:
            whatsapp_url = f"https://wa.me/{phone_digits}"
    owner = current_owner()
    record = db.session.get(BranchAvailability, place.id)
    return render_template(
        "public/place_detail.html", record=record, days=DAYS,
        arrival=published_guide(place),
        feedback=public_feedback(place, request.args.get("reviews_page", 1, type=int)),
        can_respond=owner is not None and represents(place, owner.id),
        status=availability(record, utcnow()),
        labels={s.key: s.label for s in Species.query} if record and record.emergency_capable else {},
        saved=owner is not None and db.session.get(Favorite, (owner.id, place.id)) is not None,
        managed=db.session.get(BranchManager, place.id) is not None,
        place=place,
        branches=branches,
        offerings=offerings,
        distance_km=distance_km,
        booking_url=booking_url, booking_mode=mode,
        whatsapp_url=whatsapp_url,
    ), 200, {"Cache-Control": "no-store"}
