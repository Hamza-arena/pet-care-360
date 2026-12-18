"""Approval rules shared by business applications and moderation."""
from hashlib import sha256
import math

from flask import abort

from ..extensions import db
from ..models import (
    BranchManager, BranchStaff, Business, BusinessOwner, Offering, PetOwner, Place,
    PlaceType, ReviewEvent, ReviewRequest, Service, Species, Suspension,
)
from .places import public_places
from .availability import invalidate


FIELDS = ("name", "place_type_id", "latitude", "longitude", "address", "city",
          "phone", "whatsapp", "opening_hours", "booking_url", "bookable")


def snapshot(place):
    return {
        **{key: getattr(place, key) for key in FIELDS},
        "offerings": sorted(f"{o.service_id}:{o.species_id}" for o in place.offerings),
        "business_id": place.business.id if place.business else None,
        "is_public": place.is_public,
        "is_active": place.is_active,
    }


def proposal(form):
    data = {}
    for field in FIELDS:
        value = getattr(form, field).data
        data[field] = (value.strip() or None) if isinstance(value, str) else value
    data["offerings"] = sorted(set(form.offerings.data or []))
    return data


def managed_by(place_id, account_id):
    manager = db.session.get(BranchManager, place_id)
    return bool(manager and manager.owner_id == account_id)


def can_edit(place_id, account_id):
    return managed_by(place_id, account_id) or bool(db.session.get(BranchStaff, (place_id, account_id)))


def conflicting_reviewer(admin, item=None, place=None):
    # Owner and administrator accounts have independent IDs. Match known identities
    # by normalized login and check both direct and scoped conflicts.
    account = PetOwner.query.filter_by(username=admin.username.lower()).first()
    if not account:
        return False
    if item and item.owner_id == account.id:
        return True
    if not place and item and item.place_id:
        place = db.session.get(Place, item.place_id)
    if place and can_edit(place.id, account.id):
        return True
    business_id = place.business.id if place and place.business else item.business_id if item else None
    return bool(business_id and BusinessOwner.query.filter_by(
        business_id=business_id, owner_id=account.id
    ).first())


def event(action, reason, *, item=None, place=None, admin=None, owner=None):
    db.session.add(ReviewEvent(
        request_id=item.id if item else None,
        place_id=place.id if place else item.place_id if item else None,
        action=action, reason=reason, admin_id=admin.id if admin else None,
        owner_id=owner.id if owner else None,
    ))


def location_key(data):
    name = " ".join(data["name"].casefold().split())
    return f"{name}|{data['latitude']:.4f}|{data['longitude']:.4f}"


def duplicate_location(data, exclude=None):
    # Only compare nearby pins. Shared premises with a different name remain valid.
    lat, lng = data["latitude"], data["longitude"]
    candidates = Place.query.filter(
        Place.id != exclude,
        Place.latitude.between(lat - 0.0002, lat + 0.0002),
        Place.longitude.between(lng - 0.0002, lng + 0.0002),
    )
    return any(location_key(dict(name=p.name, latitude=p.latitude, longitude=p.longitude))
               == location_key(data) for p in candidates)


def pending_key(kind, place_id, data):
    if kind in ("edit", "claim"):
        return f"place:{place_id}"
    return "new:" + sha256(location_key(data).encode()).hexdigest()


def eligible_claim(place_id):
    return (public_places(require_pin=False).filter(Place.id == place_id).first()
            and not db.session.get(BranchManager, place_id))


def apply_approval(item):
    owner = item.applicant
    if not owner or not owner.is_active:
        abort(409, "This account is unavailable.")
    place = None
    if item.place_id:
        place = Place.query.filter_by(id=item.place_id).with_for_update().first()
        if not place or db.session.get(Suspension, place.id) or snapshot(place) != item.original:
            abort(409, "The branch has changed. Request a correction before approving.")
    if item.kind == "claim":
        if not eligible_claim(place.id):
            abort(409, "This place cannot be claimed.")
        if not place.business:
            place.business = Business(name=place.name)
            db.session.flush()
        item.business_id = place.business.id
        db.session.add(BranchManager(place_id=place.id, owner_id=owner.id))
        return

    data = item.proposal
    if not PlaceType.query.filter(PlaceType.id == data["place_type_id"], PlaceType.public_filter()).first():
        abort(409, "The selected category is no longer available.")
    if not all(math.isfinite(data[key]) for key in ("latitude", "longitude")):
        abort(409)
    if duplicate_location(data, item.place_id):
        abort(409, "A matching branch already exists.")
    if item.kind == "edit":
        if not can_edit(place.id, owner.id):
            abort(409, "Branch access has been revoked.")
        invalidate(place.id)
    elif item.kind in ("register", "branch"):
        if item.kind == "register":
            business = Business(name=data["business_name"])
            db.session.add(business)
            db.session.flush()
            db.session.add(BusinessOwner(business_id=business.id, owner_id=owner.id))
        else:
            membership = BusinessOwner.query.filter_by(business_id=item.business_id, owner_id=owner.id).first()
            if not membership:
                abort(409, "Business access has changed.")
            business = membership.business
        item.business_id = business.id
        place = Place(business=business, is_public=False, is_active=True)
        db.session.add(place)
    else:
        abort(400)

    with db.session.no_autoflush:
        for key in FIELDS:
            setattr(place, key, data[key])
        existing = {(row.service_id, row.species_id): row for row in place.offerings}
        rows = []
        for pair in data["offerings"]:
            service_id, species_id = map(int, pair.split(":"))
            if not db.session.get(Service, service_id) or not db.session.get(Species, species_id):
                abort(409, "Service options changed. Request a correction.")
            rows.append(existing.get((service_id, species_id)) or
                        Offering(service_id=service_id, species_id=species_id))
        place.offerings = rows
    db.session.flush()
    if item.kind != "edit":
        item.place_id = place.id
        db.session.add(BranchManager(place_id=place.id, owner_id=owner.id))


def decide(item, decision, reason, admin):
    if conflicting_reviewer(admin, item):
        abort(403)
    allowed = {"resolved", "dismissed"} if item.kind == "report" else {"approved", "changes", "rejected"}
    if decision not in allowed or not reason or len(reason) > 1000:
        abort(400, "Choose a valid decision and provide a reason.")
    if item.status != "pending":
        abort(409, "This request has already been reviewed.")
    if decision == "approved" and not ReviewEvent.query.filter_by(
        request_id=item.id, admin_id=admin.id, action="evidence_access"
    ).first():
        abort(409, "Open the private evidence before approving.")
    # Only one reviewer may transition the same pending row, including on SQLite.
    changed = ReviewRequest.query.filter_by(id=item.id, status="pending").update(
        {"status": decision, "pending_key": None, "reason": reason}, synchronize_session=False,
    )
    if changed != 1:
        abort(409)
    if decision == "approved":
        apply_approval(item)
    event(decision, reason, item=item, admin=admin)
