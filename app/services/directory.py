"""Business mapping and human review. A match never changes a listing."""
from collections import defaultdict
from itertools import combinations
import re
from sqlalchemy.orm import selectinload

from ..extensions import db
from ..models import Business, DistinctBranches, Place, business_branches


def backfill_businesses():
    """Repair unlinked imports without moving any existing branch."""
    missing = Place.query.options(selectinload(Place.business)).filter(
        ~Place.business.has()
    ).order_by(Place.id).all()
    for place in missing:
        place.business = Business(name=place.name)
    db.session.flush()
    total = Place.query.count()
    linked = db.session.query(business_branches).count()
    if linked != total or Place.query.filter(~Place.business.has()).first():
        raise ValueError("Place and business mapping counts do not reconcile.")
    return total, linked, len(missing)


def _normalized(value):
    return " ".join((value or "").casefold().split())


def duplicate_candidates(limit=50):
    groups = defaultdict(list)
    for place in Place.query.filter_by(is_active=True).order_by(Place.id):
        phone = re.sub(r"\D", "", place.phone or "")
        if len(phone) >= 7:
            groups[("Phone", phone)].append(place)
        name, city = _normalized(place.name), _normalized(place.city)
        if name and city:
            groups[("Name and city", name, city)].append(place)
        if place.latitude is not None and place.longitude is not None:
            groups[("Nearby pins", round(place.latitude, 4), round(place.longitude, 4))].append(place)
    reviewed = {(d.first_id, d.second_id) for d in DistinctBranches.query}
    candidates = {}
    for (reason, *_), rows in groups.items():
        for first, second in combinations(rows, 2):
            pair = first.id, second.id
            if pair in reviewed or pair in candidates:
                continue
            candidates[pair] = (first, second, reason)
            if len(candidates) >= limit:
                return list(candidates.values())
    return list(candidates.values())
