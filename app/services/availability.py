"""Local wall-clock schedules. Emergency confirmations use UTC epoch seconds."""
from datetime import date, datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import current_app

from ..extensions import db
from ..models import BranchAvailability, Place
from .places import public_places, within_radius


DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
CLOCK = r"(?:[01]\d|2[0-3]):[0-5]\d"


def local_zone(name):
    if not name or len(name) > 80 or not re.fullmatch(r"[\w+/-]+", name):
        raise ValueError("Enter an IANA time zone such as Asia/Karachi.")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Unknown time zone. Try Asia/Karachi.") from exc


def minutes(clock):
    return int(clock[:2]) * 60 + int(clock[3:])


def intervals(text):
    if text.lower() == "closed":
        return []
    rows = []
    for pair in text.split(","):
        match = re.fullmatch(fr"({CLOCK})\s*-\s*({CLOCK}|24:00)", pair.strip())
        if not match:
            raise ValueError("Use 09:00-17:00, a comma between shifts, or closed.")
        start, end = map(minutes, match.groups())
        if start == end:
            raise ValueError("Use 00:00-24:00 for all day.")
        rows.append([start, end + 1440 if end < start else end])
    rows.sort()
    if any(a[1] > b[0] for a, b in zip(rows, rows[1:])):
        raise ValueError("Shifts starting on the same day must not overlap.")
    return rows


def read_schedule(form):
    zone = form.get("zone", "").strip()
    local_zone(zone)
    weekly = {}
    special = {}
    for index, day in enumerate(DAYS):
        value = form.get(day, "").strip()
        if value:
            weekly[str(index)] = intervals(value)
    for line in form.get("special", "").splitlines():
        if not line.strip():
            continue
        parts = line.split(maxsplit=1)
        try:
            key = date.fromisoformat(parts[0]).isoformat()
        except ValueError as exc:
            raise ValueError("Use YYYY-MM-DD followed by hours or closed.") from exc
        if len(parts) != 2 or key in special or key != parts[0]:
            raise ValueError("Enter each date once, followed by hours or closed.")
        special[key] = intervals(parts[1].strip())
    return zone, weekly, special


def display_hours(rows):
    if rows is None:
        return ""

    def clock(value):
        if value > 1440:
            value -= 1440
        return f"{value // 60:02d}:{value % 60:02d}"

    return ", ".join(f"{clock(start)}-{clock(end)}" for start, end in rows) or "Closed"


def opening_status(record, now):
    if not record:
        return "Unknown"
    try:
        local = now.astimezone(local_zone(record.zone))
    except ValueError:
        return "Unknown"
    day = local.date()
    minute = local.hour * 60 + local.minute

    def shifts(when):
        return record.special.get(when.isoformat(), record.weekly.get(str(when.weekday())))

    # A dated exception replaces the entire calendar day, including overnight carry.
    if day.isoformat() not in record.special:
        yesterday = shifts(day - timedelta(days=1))
        if any(end > 1440 + minute for _, end in yesterday or []):
            return "Open"
    today = shifts(day)
    if today is None:
        return "Unknown"
    return "Open" if any(start <= minute < end for start, end in today) else "Closed"


def freshness():
    return max(0, current_app.config.get("EMERGENCY_FRESHNESS_MINUTES", 30)) * 60


def clear_confirmation(record):
    record.accepting = record.source = record.confirmed_at = record.expires_at = None


def invalidate(place_id):
    record = db.session.get(BranchAvailability, place_id)
    if record:
        clear_confirmation(record)


def availability(record, now):
    result = dict(hours=opening_status(record, now), emergency="Unknown", capable=False,
                  source=None, confirmed_at=None, expires_at=None, animals=[],
                  zone=record.zone if record else None, checked_at=int(now.timestamp()))
    if not record or not record.emergency_capable or not record.animals:
        return result
    result.update(capable=True, animals=record.animals)
    if not record.source or not record.confirmed_at or not record.expires_at or record.accepting is None:
        return result
    # Shortening the window takes effect immediately. Extending it cannot revive an old record.
    expiry = min(record.expires_at, record.confirmed_at + freshness())
    if result["checked_at"] < record.confirmed_at:
        return result
    result.update(source=record.source, confirmed_at=record.confirmed_at, expires_at=expiry)
    if result["checked_at"] < expiry:
        result["emergency"] = "Available" if record.accepting else "Unavailable"
    return result


def local_time(epoch, zone):
    return datetime.fromtimestamp(epoch, timezone.utc).astimezone(local_zone(zone)).strftime("%d %b %Y, %H:%M %Z")


def emergency_contacts(lat, lng, radius, animal, now):
    # Emergency eligibility is independent of general directory offerings and paid placement.
    query = public_places().join(BranchAvailability, Place.id == BranchAvailability.place_id).filter(
        BranchAvailability.emergency_capable.is_(True), Place.phone.isnot(None),
    )
    nearby = within_radius(query, lat, lng, radius)
    records = {row.place_id: row for row in BranchAvailability.query.filter(
        BranchAvailability.place_id.in_([p.id for _, p in nearby])
    )}
    groups = {"Available": [], "Unknown": [], "Unavailable": []}
    for distance, place in nearby:
        data = availability(records.get(place.id), now)
        if not data["capable"] or animal and animal not in data["animals"]:
            continue
        phone = re.sub(r"[\s().-]", "", place.phone)
        if not re.fullmatch(r"\+?[0-9]{3,15}", phone):
            continue
        group = groups[data["emergency"]]
        if len(group) < 20:
            group.append(dict(place=place, distance=distance, phone=phone, status=data))
    return groups
