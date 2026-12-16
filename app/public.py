import re
from urllib.parse import urlparse

from flask import Blueprint, abort, jsonify, render_template, request

from .models import Place
from .services.places import haversine_km


public_bp = Blueprint("public", __name__)


@public_bp.get("/find-care")
def find_care():
    return render_template("public/find_care.html")


@public_bp.get("/places/<int:place_id>")
def place_detail(place_id):
    place = Place.query.filter_by(id=place_id, is_active=True, is_public=True).first()
    if place is None or not place.place_type.is_active:
        abort(404)
    distance_km = None
    try:
        lat = float(request.args["lat"])
        lng = float(request.args["lng"])
        distance_km = round(haversine_km(lat, lng, place.latitude, place.longitude), 1)
    except (KeyError, TypeError, ValueError):
        pass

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
            bookable=bool(place.bookable),
            booking_url=place.booking_url,
            distance_km=distance_km,
        )

    booking_url = place.booking_url
    if booking_url:
        parsed = urlparse(booking_url)
        if parsed.scheme != "https" or not parsed.netloc:
            booking_url = None
    whatsapp_url = None
    if place.whatsapp:
        phone_digits = re.sub(r"\D", "", place.whatsapp)
        if phone_digits:
            whatsapp_url = f"https://wa.me/{phone_digits}"
    return render_template(
        "public/place_detail.html",
        place=place,
        distance_km=distance_km,
        booking_url=booking_url,
        whatsapp_url=whatsapp_url,
    )
