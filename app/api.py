from flask import Blueprint, jsonify, request, url_for

from .models import BookingPolicy, Category, Place, PlaceType, Service, Species
from .services.geocoding import (
    GeocoderProviderError,
    GeocoderThrottled,
    InvalidGeocoderQuery,
    geocoding_service,
)
from .services.places import find_in_view, find_nearby, public_places
from .services.arrival import published_guide
from .services.booking import bookable
from .services.discovery import interpret
from .services.metrics import placements, sponsorship_enabled


api_bp = Blueprint("api", __name__, url_prefix="/api")


def api_error(code, message, status=400):
    return jsonify(error={"code": code, "message": message}), status


@api_bp.post("/interpret")
def interpret_search():
    query = request.form.get("query", "").strip()
    if not 1 <= len(query) <= 120:
        return api_error("invalid_query", "Enter up to 120 characters.")
    response = jsonify(interpret(query))
    response.cache_control.no_store = True
    return response


@api_bp.get("/places/<int:place_id>/arrival")
def arrival(place_id):
    place = public_places().filter(Place.id == place_id).first_or_404()
    return jsonify(id=place.id, name=place.name, lat=place.latitude, lng=place.longitude,
                   guide=published_guide(place))


@api_bp.get("/place-types")
def place_types():
    values = PlaceType.query.filter(PlaceType.public_filter()).order_by(PlaceType.label.asc()).all()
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


def _directory_filters():
    category = request.args.get("category")
    species = request.args.get("species")
    services = set(request.args.getlist("service"))
    if category and not Category.query.filter_by(key=category, is_active=True).first():
        raise ValueError("Choose an active category.")
    if species and not Species.query.filter_by(key=species).first():
        raise ValueError("Unknown animal type.")
    if services and (len(services) > 12 or Service.query.filter(Service.key.in_(services)).count() != len(services)):
        raise ValueError("Choose up to 12 listed services.")
    return dict(category=category, species=species, services=services)


@api_bp.get("/places/nearby")
def nearby_places():
    required = ("lat", "lng", "radius_km")
    missing = [name for name in required if request.args.get(name) in (None, "")]
    if missing:
        return api_error("missing_parameter", f"Missing required parameter(s): {', '.join(missing)}.")

    place_type = request.args.get("type") or None
    if place_type:
        type_exists = PlaceType.query.filter(PlaceType.public_filter(), PlaceType.key == place_type).first()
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
            sort=request.args.get("sort", "distance"),
            **_directory_filters(),
        )
    except ValueError as exc:
        return api_error("invalid_parameter", str(exc))

    origin_lat = round(float(request.args.get("lat")), 3)
    origin_lng = round(float(request.args.get("lng")), 3)
    modes = _booking_modes([place.id for _, place in nearby])
    results = [
        _place_summary(place, modes, distance, lat=origin_lat, lng=origin_lng)
        for distance, place in nearby
    ]
    response = _discovery_response(results, total_count)
    if request.args.get("sort") == "hours":
        response.cache_control.no_store = True
    return response


def _discovery_response(results, count):
    data = dict(results=results, total_count=count)
    if request.args.get("include_sponsored") == "1" and sponsorship_enabled():
        eligible = placements([row["id"] for row in results])
        for row in results:
            if row["id"] in eligible:
                data["sponsored"] = dict(place=row, label="Sponsored", seconds_left=eligible[row["id"]])
                break
        response = jsonify(data)
        response.cache_control.no_store = True
        return response
    return jsonify(data)


def _booking_modes(ids):
    return {p.place_id: p.mode for p in BookingPolicy.query.filter(BookingPolicy.place_id.in_(ids))} if ids else {}


def _place_summary(place, modes, distance=None, **origin):
    mode = modes.get(place.id)
    return {
        "id": place.id,
        "name": place.name,
        "type": place.place_type.key,
        "type_label": place.place_type.label,
        "lat": place.latitude,
        "lng": place.longitude,
        "distance_km": round(distance, 1) if distance is not None else None,
        "address": place.address,
        "phone": place.phone,
        "bookable": bookable(place, mode),
        "clinic_url": url_for("public.place_detail", place_id=place.id, **origin),
    }


@api_bp.get("/places/viewport")
def viewport_places():
    bounds = ("south", "west", "north", "east")
    if any(not request.args.get(key) for key in bounds):
        return api_error("missing_parameter", "Provide south, west, north and east.")
    place_type = request.args.get("type") or None
    if place_type and not PlaceType.query.filter(PlaceType.public_filter(), PlaceType.key == place_type).first():
        return api_error("invalid_type", "type must match an active place type.")
    try:
        rows, count = find_in_view(
            *(request.args[key] for key in bounds),
            place_type=place_type,
            limit=_int_query_arg("limit", 100),
            offset=_int_query_arg("offset", 0),
            **_directory_filters(),
        )
    except ValueError as exc:
        return api_error("invalid_parameter", str(exc))
    modes = _booking_modes([place.id for place in rows])
    return _discovery_response([_place_summary(place, modes) for place in rows], count)
