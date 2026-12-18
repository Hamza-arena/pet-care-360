from math import asin, cos, degrees, isfinite, pi, radians, sin, sqrt

from sqlalchemy import and_

from ..models import BranchAvailability, Category, Offering, Place, PlaceType, Service, Species, Suspension, utcnow


EARTH_RADIUS_KM = 6371.0088
ALLOWED_RADII_KM = (5.0, 10.0, 20.0)


def haversine_km(lat1, lon1, lat2, lon2):
    """Return the great-circle distance between two WGS84 coordinate pairs."""
    values = (lat1, lon1, lat2, lon2)
    if not all(isfinite(float(value)) for value in values):
        raise ValueError("Coordinates must be finite numbers.")
    if not -90 <= float(lat1) <= 90 or not -90 <= float(lat2) <= 90:
        raise ValueError("Latitude must be between -90 and 90.")
    if not -180 <= float(lon1) <= 180 or not -180 <= float(lon2) <= 180:
        raise ValueError("Longitude must be between -180 and 180.")

    lat_delta = radians(float(lat2) - float(lat1))
    lon_delta = radians(float(lon2) - float(lon1))
    lat1_rad = radians(float(lat1))
    lat2_rad = radians(float(lat2))
    a = sin(lat_delta / 2) ** 2 + cos(lat1_rad) * cos(lat2_rad) * sin(lon_delta / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(min(1.0, a)))


def _bounding_box(lat, lng, radius_km):
    lat_delta = degrees(radius_km / EARTH_RADIUS_KM)
    min_lat = max(-90.0, lat - lat_delta)
    max_lat = min(90.0, lat + lat_delta)

    cos_lat = cos(radians(lat))
    if abs(cos_lat) < 1e-12:
        lon_delta = 180.0
    else:
        lon_delta = min(180.0, degrees(radius_km / (EARTH_RADIUS_KM * abs(cos_lat))))
    min_lng = max(-180.0, lng - lon_delta)
    max_lng = min(180.0, lng + lon_delta)
    return min_lat, max_lat, min_lng, max_lng


def _validate_radius(radius_km):
    try:
        value = float(radius_km)
    except (TypeError, ValueError) as exc:
        raise ValueError("radius_km must be one of 5, 10, or 20.") from exc
    if not isfinite(value) or value not in ALLOWED_RADII_KM:
        raise ValueError("radius_km must be one of 5, 10, or 20.")
    return value


def _validate_origin(lat, lng):
    try:
        lat = float(lat)
        lng = float(lng)
    except (TypeError, ValueError) as exc:
        raise ValueError("lat and lng must be numeric.") from exc
    if not isfinite(lat) or not isfinite(lng):
        raise ValueError("lat and lng must be finite numbers.")
    if not -90 <= lat <= 90:
        raise ValueError("lat must be between -90 and 90.")
    if not -180 <= lng <= 180:
        raise ValueError("lng must be between -180 and 180.")
    return lat, lng


def _page(limit, offset):
    try:
        limit = int(limit)
        offset = int(offset)
    except (TypeError, ValueError) as exc:
        raise ValueError("limit and offset must be integers.") from exc
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100.")
    if offset < 0:
        raise ValueError("offset cannot be negative.")
    if offset > 2**63 - 1:
        raise ValueError("offset is too large.")
    return limit, offset


def public_places(place_type=None, *, category=None, services=(), species=None, require_pin=True):
    query = (
        Place.query.join(PlaceType)
        .filter(
            Place.is_active.is_(True),
            Place.is_public.is_(True),
            ~Place.id.in_(Suspension.query.with_entities(Suspension.place_id)),
            PlaceType.public_filter(),
        )
    )
    if require_pin:
        query = query.filter(Place.latitude.isnot(None), Place.longitude.isnot(None))
    if place_type:
        query = query.filter(PlaceType.key == place_type)
    if category:
        query = query.filter(PlaceType.category.has(Category.key == category))
    # Each requested service must support the selected animal at this branch.
    # Separate EXISTS clauses prevent unrelated rows matching across species.
    animal = [Offering.species.has(Species.key == species)] if species else []
    if species and not services:
        query = query.filter(Place.offerings.any(*animal))
    for service in services:
        query = query.filter(Place.offerings.any(and_(
            Offering.service.has(Service.key == service), *animal,
        )))
    return query


def find_in_view(south, west, north, east, place_type=None, limit=100, offset=0, **filters):
    """Return a bounded page without assuming a user origin."""
    south, west = _validate_origin(south, west)
    north, east = _validate_origin(north, east)
    if south >= north or west >= east:
        raise ValueError("Bounds must run from southwest to northeast.")
    if north - south > 2 or east - west > 2:
        raise ValueError("Zoom in to search a smaller area.")
    limit, offset = _page(limit, offset)
    query = public_places(place_type, **filters).filter(
        Place.latitude.between(south, north),
        Place.longitude.between(west, east),
    )
    count = query.count()
    rows = query.order_by(Place.name, Place.id).limit(limit).offset(offset).all()
    return rows, count


def within_radius(query, lat, lng, radius_km):
    """Apply the bounding box and exact distance before ranking or pagination."""
    lat, lng = _validate_origin(lat, lng)
    radius_km = _validate_radius(radius_km)
    min_lat, max_lat, min_lng, max_lng = _bounding_box(lat, lng, radius_km)
    query = query.filter(
        and_(
            Place.latitude >= min_lat,
            Place.latitude <= max_lat,
            Place.longitude >= min_lng,
            Place.longitude <= max_lng,
        )
    )

    nearby = []
    for place in query:
        distance = haversine_km(lat, lng, place.latitude, place.longitude)
        if distance <= radius_km + 1e-9:
            nearby.append((distance, place))
    nearby.sort(key=lambda item: (item[0], item[1].id))
    return nearby


def find_nearby(lat, lng, radius_km, place_type=None, limit=100, offset=0, sort="distance", **filters):
    """Find visible places with a SQL bounding-box prefilter and exact sorting."""
    limit, offset = _page(limit, offset)
    if sort not in ("distance", "hours"):
        raise ValueError("Choose distance or hours sorting.")
    nearby = within_radius(public_places(place_type, **filters), lat, lng, radius_km)
    if sort == "hours":
        from .availability import opening_status

        now = utcnow()
        ids = [place.id for _, place in nearby]
        priority = {"Open": 0, "Unknown": 1, "Closed": 2}
        ranks = {}
        for start in range(0, len(ids), 500):
            rows = BranchAvailability.query.filter(BranchAvailability.place_id.in_(ids[start:start + 500]))
            ranks.update((row.place_id, priority[opening_status(row, now)]) for row in rows)
        nearby.sort(key=lambda pair: (ranks.get(pair[1].id, 1), pair[0], pair[1].id))
    total_count = len(nearby)
    return nearby[offset : offset + limit], total_count
