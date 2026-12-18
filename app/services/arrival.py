"""Publish only recently checked arrival information for the same branch location."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from math import isfinite
from time import time

from ..extensions import db
from ..models import ArrivalGuide
from .places import haversine_km


VALID_SECONDS = 90 * 86400


def location_digest(place):
    location = [place.id, place.name, place.address, place.city, place.latitude, place.longitude]
    return sha256(json.dumps(location).encode()).hexdigest()


def _side(a, b, p):
    cross = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    return 0 if abs(cross) < 1e-14 else (1 if cross > 0 else -1)


def _intersect(a, b, c, d):
    for axis in (0, 1):
        if max(a[axis], b[axis]) < min(c[axis], d[axis]) or max(c[axis], d[axis]) < min(a[axis], b[axis]):
            return False
    return _side(a, b, c) * _side(a, b, d) <= 0 and _side(c, d, a) * _side(c, d, b) <= 0


def validate_outline(ring, place):
    """Simple, closed, local GeoJSON exterior ring. Reject holes and boundary pins."""
    if not isinstance(ring, list) or not 4 <= len(ring) <= 65 or ring[0] != ring[-1]:
        raise ValueError("Close the outline by repeating the first point. Use 3 to 64 corners.")
    for point in ring:
        if (not isinstance(point, list) or len(point) != 2
                or any(type(n) not in (int, float) or not -180 <= n <= 180 or not isfinite(n) for n in point)):
            raise ValueError("Use numeric longitude, latitude pairs.")
        if haversine_km(place.latitude, place.longitude, point[1], point[0]) > 0.15:
            raise ValueError("Every corner must be within 150 metres of this pin.")
    edges = list(zip(ring, ring[1:]))
    pin = (place.longitude, place.latitude)
    inside = False
    for i, (a, b) in enumerate(edges):
        if not _side(edges[i - 1][0], a, b):
            raise ValueError("Remove repeated or collinear corners.")
        for j, (c, d) in enumerate(edges[:i]):
            if j == i - 1 or (j == 0 and i == len(edges) - 1):
                continue
            if _intersect(a, b, c, d):
                raise ValueError("The outline cannot cross itself.")
        if _intersect(a, b, pin, pin):
            raise ValueError("A boundary pin cannot identify the building.")
        if (a[1] > pin[1]) != (b[1] > pin[1]):
            crossing = a[0] + (b[0] - a[0]) * (pin[1] - a[1]) / (b[1] - a[1])
            if crossing > pin[0]:
                inside = not inside
    if not inside:
        raise ValueError("The verified building must contain this branch pin.")


def checked_fields(form, place):
    if place.latitude is None or place.longitude is None or form.get("location") != location_digest(place):
        raise ValueError("Check the current branch pin and reload before verifying.")
    if form.get("verified") != "yes":
        raise ValueError("Confirm independent verification and permission to publish.")
    evidence = form.get("evidence", "").strip()
    entrance = form.get("entrance", "").strip()
    parking = form.get("parking", "").strip()
    raw = form.get("outline", "").strip()
    if not 3 <= len(evidence) <= 200 or max(len(entrance), len(parking)) > 240 or len(raw) > 4096:
        raise ValueError("Supply a source reference and keep each field within its limit.")
    if not (entrance or parking or raw) or "\x00" in evidence + entrance + parking:
        raise ValueError("Provide at least one valid arrival detail.")
    ring = None
    if raw:
        try:
            ring = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise ValueError("Enter a JSON array of outline points.") from exc
        validate_outline(ring, place)
    return dict(entrance=entrance, parking=parking, evidence=evidence, footprint=ring,
                location_digest=location_digest(place), verified_at=int(time()))


def published_guide(place):
    guide = db.session.get(ArrivalGuide, place.id)
    if (not guide or guide.location_digest != location_digest(place)
            or not 0 <= time() - guide.verified_at < VALID_SECONDS):
        return None
    return dict(entrance=guide.entrance, parking=guide.parking, footprint=guide.footprint,
                checked=datetime.fromtimestamp(guide.verified_at, timezone.utc).date().isoformat())
