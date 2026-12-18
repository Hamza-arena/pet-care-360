"""Daily business facts without visitor identifiers, coordinates or search terms."""
from datetime import timedelta
from hashlib import sha256
import re

from flask import current_app
from sqlalchemy import func, select

from ..extensions import db
from ..models import BusinessMetric, Place, SandboxSubscription, business_branches, utcnow
from .places import public_places


LABELS = {
    "impression": "Listing impressions",
    "profile": "Profile views",
    "call": "Call clicks",
    "whatsapp": "WhatsApp clicks",
    "directions": "Direction clicks",
    "request": "Booking requests",
    "confirmation": "Confirmed appointments",
}
CHANNELS = {
    "organic": {"impression", "call", "directions"},
    "sponsored": {"impression", "call", "directions"},
    "profile": {"profile", "call", "whatsapp", "directions"},
}


def active(plan, now):
    return bool(plan and not plan.cancelled and plan.starts_at <= now < plan.expires_at)


def sponsorship_enabled():
    return current_app.config.get("SPONSORED_PLACEMENTS_ENABLED") is True


def placements(place_ids):
    """Only consider already eligible public search results from the current page."""
    if not sponsorship_enabled() or not place_ids:
        return {}
    now = int(utcnow().timestamp())
    rows = SandboxSubscription.query.join(
        business_branches, business_branches.c.business_id == SandboxSubscription.business_id,
    ).filter(
        business_branches.c.place_id == SandboxSubscription.sponsored_place_id,
        SandboxSubscription.sponsored_place_id.in_(place_ids),
        SandboxSubscription.starts_at <= now, SandboxSubscription.expires_at > now,
        SandboxSubscription.cancelled.is_(False),
    )
    return {row.sponsored_place_id: row.expires_at - now for row in rows}


def digest(namespace, token):
    return sha256(f"{namespace}:{token}".encode()).hexdigest()


def insert_once(rows):
    if not rows:
        return
    if db.engine.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    db.session.execute(insert(BusinessMetric).values(rows).on_conflict_do_nothing(
        index_elements=[BusinessMetric.digest],
    ))


def booking_metric(reference, place_id, kind):
    """Run in the appointment transaction. A later confirmation keeps the original tenant."""
    if kind == "request":
        business_id = db.session.scalar(select(business_branches.c.business_id).where(
            business_branches.c.place_id == place_id
        ))
    elif kind == "confirmation":
        business_id = db.session.scalar(select(BusinessMetric.business_id).where(
            BusinessMetric.digest == digest("request", reference), BusinessMetric.place_id == place_id,
        ))
    else:
        raise ValueError("Unknown booking metric")
    if business_id is not None:
        insert_once([dict(digest=digest(kind, reference), place_id=place_id, business_id=business_id,
                          source="booking", kind=kind, day=utcnow().date())])


def valid_event(event):
    return (
        isinstance(event, dict) and set(event) == {"id", "place_id", "kind", "source"}
        and isinstance(event["id"], str) and re.fullmatch("[0-9a-f]{32}", event["id"])
        and type(event["place_id"]) is int and 0 < event["place_id"] < 2**31
        and isinstance(event["source"], str) and isinstance(event["kind"], str)
        and event["kind"] in CHANNELS.get(event["source"], set())
    )


def capture(events):
    if not isinstance(events, list) or not 1 <= len(events) <= 40 or not all(map(valid_event, events)):
        raise ValueError("Invalid metric batch")
    ids = {item["place_id"] for item in events}
    branches = public_places(require_pin=False).join(
        business_branches, business_branches.c.place_id == Place.id
    ).filter(Place.id.in_(ids)).with_entities(
        Place.id, business_branches.c.business_id, Place.phone.isnot(None).label("has_phone"),
        Place.whatsapp.isnot(None).label("has_whatsapp"),
        (Place.latitude.isnot(None) & Place.longitude.isnot(None)).label("pinned"),
    )
    eligible = {row.id: row for row in branches}
    promoted = placements([e["place_id"] for e in events if e["source"] == "sponsored"])
    rows = []
    today = utcnow().date()
    for item in events:
        branch = eligible.get(item["place_id"])
        kind, source = item["kind"], item["source"]
        if branch is None or (source == "sponsored" and branch.id not in promoted):
            continue
        if (source != "profile" or kind == "directions") and not branch.pinned:
            continue
        if (kind == "call" and not branch.has_phone) or (kind == "whatsapp" and not branch.has_whatsapp):
            continue
        rows.append(dict(digest=digest("browser", item["id"]), business_id=branch.business_id,
                         place_id=branch.id, kind=kind, source=source, day=today))
    insert_once(rows)
    db.session.commit()


def report(business_id, branch_ids, days):
    today = utcnow().date()
    start = today - timedelta(days=days - 1)
    counts = BusinessMetric.query.with_entities(
        BusinessMetric.place_id, BusinessMetric.day, BusinessMetric.kind, BusinessMetric.source, func.count()
    ).filter(
        BusinessMetric.business_id == business_id, BusinessMetric.place_id.in_(branch_ids),
        BusinessMetric.day.between(start, today),
    ).group_by(BusinessMetric.place_id, BusinessMetric.day, BusinessMetric.kind, BusinessMetric.source)
    totals = dict.fromkeys(LABELS, 0)
    by_branch = {pid: totals.copy() for pid in branch_ids}
    sponsored = totals.copy()
    daily = {start + timedelta(days=i): 0 for i in range(days)}
    for pid, day, kind, source, count in counts:
        totals[kind] += count
        by_branch[pid][kind] += count
        if source == "sponsored":
            sponsored[kind] += count
        if kind == "profile":
            daily[day] += count
    return dict(totals=totals, sponsored=sponsored, by_branch=by_branch,
                daily=daily, peak=max(1, max(daily.values())), start=start, today=today)
