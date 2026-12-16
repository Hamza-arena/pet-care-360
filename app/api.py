from flask import Blueprint, jsonify, request, url_for

from .models import PlaceType
from .services.geocoding import (
    GeocoderProviderError,
    GeocoderThrottled,
    InvalidGeocoderQuery,
    geocoding_service,
)
from .services.places import find_nearby


api_bp = Blueprint("api", __name__, url_prefix="/api")


def api_error(code, message, status=400):
    return jsonify(error={"code": code, "message": message}), status


@api_bp.get("/place-types")
def place_types():
    values = PlaceType.query.filter_by(is_active=True).order_by(PlaceType.label.asc()).all()
    return jsonify(place_types=[{"key": value.key, "label": value.label} for value in values])


@api_bp.get("/geocode")
def geocode():
    try:
        results, _cache_hit = geocoding_service().search(request.args.get("q", ""))
    except InvalidGeocoderQuery as exc:
        return api_error("invalid_query", str(exc))
    except GeocoderThrottled:
        return api_error("rate_limited", "Area search is busy. Please try again in a moment.", 429)
    except GeocoderProviderError:
        return api_error(
            "geocoder_unavailable",
            "Area search is unavailable right now. Click the map to drop a pin.",
            502,
        )
    return jsonify(results=results)


def _int_query_arg(name, default):
    value = request.args.get(name, default)
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer.")


@api_bp.get("/places/nearby")
def nearby_places():
    required = ("lat", "lng", "radius_km")
    missing = [name for name in required if request.args.get(name) in (None, "")]
    if missing:
        return api_error("missing_parameter", f"Missing required parameter(s): {', '.join(missing)}.")

    place_type = request.args.get("type") or None
    if place_type:
        type_exists = PlaceType.query.filter_by(key=place_type, is_active=True).first()
        if type_exists is None:
            return api_error("invalid_type", "type must match an active place type.")

    try:
        limit = _int_query_arg("limit", 100)
        offset = _int_query_arg("offset", 0)
        nearby, total_count = find_nearby(
            request.args.get("lat"),
            request.args.get("lng"),
            request.args.get("radius_km"),
            place_type=place_type,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        return api_error("invalid_parameter", str(exc))

    origin_lat = round(float(request.args.get("lat")), 3)
    origin_lng = round(float(request.args.get("lng")), 3)
    results = [
        {
            "id": place.id,
            "name": place.name,
            "type": place.place_type.key,
            "type_label": place.place_type.label,
            "lat": place.latitude,
            "lng": place.longitude,
            "distance_km": round(distance, 1),
            "address": place.address,
            "phone": place.phone,
            "bookable": bool(place.bookable),
            "clinic_url": url_for("public.place_detail", place_id=place.id, lat=origin_lat, lng=origin_lng),
        }
        for distance, place in nearby
    ]
    return jsonify(results=results, total_count=total_count)
