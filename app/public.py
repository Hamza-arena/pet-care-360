from flask import Blueprint, abort, jsonify, render_template

from .models import Place


public_bp = Blueprint("public", __name__)


@public_bp.get("/find-care")
def find_care():
    return render_template("public/find_care.html")


@public_bp.get("/places/<int:place_id>")
def place_detail(place_id):
    place = Place.query.filter_by(id=place_id, is_active=True, is_public=True).first()
    if place is None or not place.place_type.is_active:
        abort(404)
    return jsonify(
        id=place.id,
        name=place.name,
        type=place.place_type.key,
        address=place.address,
        city=place.city,
        phone=place.phone,
        whatsapp=place.whatsapp,
        bookable=bool(place.bookable),
        booking_url=place.booking_url,
    )
