from datetime import datetime, timezone
from urllib.parse import urlparse

from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow():
    return datetime.now(timezone.utc)


class TimestampMixin:
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class AdminUser(TimestampMixin, db.Model):
    __tablename__ = "admin_users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False, unique=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    last_login_at = db.Column(db.DateTime(timezone=True), nullable=True)

    def set_password(self, password):
        if not password or len(password) < 12:
            raise ValueError("Admin passwords must be at least 12 characters long.")
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return bool(self.password_hash) and check_password_hash(self.password_hash, password)


class Business(db.Model):
    __tablename__ = "businesses"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    branches = db.relationship("Place", secondary="business_branches", back_populates="business")


class CatalogEntry:
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(50), unique=True, nullable=False)
    label = db.Column(db.String(100), nullable=False)


class Category(CatalogEntry, db.Model):
    __tablename__ = "categories"
    is_active = db.Column(db.Boolean, nullable=False, default=True)


class Service(CatalogEntry, db.Model):
    __tablename__ = "services"


class Species(CatalogEntry, db.Model):
    __tablename__ = "species"


# One mapping per existing row. The legacy tables and their primary keys stay intact.
business_branches = db.Table(
    "business_branches",
    db.Column("place_id", db.ForeignKey("places.id"), primary_key=True, autoincrement=False),
    db.Column("business_id", db.ForeignKey("businesses.id"), nullable=False, index=True),
)
category_types = db.Table(
    "category_types",
    db.Column("place_type_id", db.ForeignKey("place_types.id"), primary_key=True, autoincrement=False),
    db.Column("category_id", db.ForeignKey("categories.id"), nullable=False, index=True),
)


class Offering(db.Model):
    __tablename__ = "branch_offerings"
    place_id = db.Column(db.ForeignKey("places.id"), primary_key=True)
    service_id = db.Column(db.ForeignKey("services.id"), primary_key=True)
    species_id = db.Column(db.ForeignKey("species.id"), primary_key=True)
    service = db.relationship(Service, lazy="joined")
    species = db.relationship(Species, lazy="joined")


class DistinctBranches(db.Model):
    __tablename__ = "distinct_branches"
    first_id = db.Column(db.ForeignKey("places.id"), primary_key=True)
    second_id = db.Column(db.ForeignKey("places.id"), primary_key=True)
    __table_args__ = (db.CheckConstraint("first_id < second_id", name="ck_branch_order"),)


class PetOwner(db.Model):
    """Personal identity only. Never grants admin or business membership."""
    __tablename__ = "pet_owners"
    __table_args__ = (db.CheckConstraint("radius_km IN (5, 10, 20)", name="ck_owner_radius"),)

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(40), nullable=False, unique=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    radius_km = db.Column(db.Integer, nullable=False, default=5)
    list_view = db.Column(db.Boolean, nullable=False, default=False)


class PetNotice(db.Model):
    __tablename__ = "pet_notices"
    id = db.Column(db.String(32), primary_key=True)
    owner_id = db.Column(db.ForeignKey("pet_owners.id"), nullable=False)
    kind = db.Column(db.String(8), nullable=False)
    animal = db.Column(db.String(16), nullable=False)
    color = db.Column(db.String(16), nullable=False)
    area = db.Column(db.String(64), nullable=False)
    state = db.Column(db.String(16), nullable=False)
    expires_at = db.Column(db.BigInteger, nullable=False, index=True)
    photo = db.deferred(db.Column(db.LargeBinary))


class NoticeMessage(db.Model):
    __tablename__ = "notice_messages"
    id = db.Column(db.Integer, primary_key=True)
    notice_id = db.Column(db.ForeignKey("pet_notices.id"), nullable=False, index=True)
    sender_id = db.Column(db.ForeignKey("pet_owners.id"), nullable=False)
    recipient_id = db.Column(db.ForeignKey("pet_owners.id"), nullable=False)
    body = db.Column(db.String(400), nullable=False)


class NoticeFlag(db.Model):
    __tablename__ = "notice_flags"
    notice_id = db.Column(db.ForeignKey("pet_notices.id"), primary_key=True)
    owner_id = db.Column(db.ForeignKey("pet_owners.id"), primary_key=True)
    reason = db.Column(db.String(32), nullable=False)


class NoticeSubscription(db.Model):
    __tablename__ = "notice_subscriptions"
    owner_id = db.Column(db.ForeignKey("pet_owners.id"), primary_key=True)
    area = db.Column(db.String(64), primary_key=True)


class NoticeAlert(db.Model):
    """Local delivery record. No external notification transport."""
    __tablename__ = "notice_alerts"
    notice_id = db.Column(db.ForeignKey("pet_notices.id"), primary_key=True)
    owner_id = db.Column(db.ForeignKey("pet_owners.id"), primary_key=True)


class OwnerSession(db.Model):
    __tablename__ = "owner_sessions"

    digest = db.Column(db.String(64), primary_key=True)
    owner_id = db.Column(db.ForeignKey("pet_owners.id", ondelete="CASCADE"), nullable=False, index=True)
    expires_at = db.Column(db.BigInteger, nullable=False, index=True)
    owner = db.relationship(PetOwner, lazy="joined")


class PetProfile(db.Model):
    __tablename__ = "pet_profiles"

    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.ForeignKey("pet_owners.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    animal = db.Column(db.String(100), nullable=False)
    breed = db.Column(db.String(100))


class Favorite(db.Model):
    __tablename__ = "favorites"

    owner_id = db.Column(db.ForeignKey("pet_owners.id", ondelete="CASCADE"), primary_key=True)
    place_id = db.Column(db.ForeignKey("places.id", ondelete="CASCADE"), primary_key=True)


class BusinessOwner(db.Model):
    __tablename__ = "business_owners"
    business_id = db.Column(db.ForeignKey("businesses.id"), primary_key=True, autoincrement=False)
    owner_id = db.Column(db.ForeignKey("pet_owners.id"), nullable=False, index=True)
    business = db.relationship(Business)


class BranchManager(db.Model):
    __tablename__ = "branch_managers"
    place_id = db.Column(db.ForeignKey("places.id"), primary_key=True, autoincrement=False)
    owner_id = db.Column(db.ForeignKey("pet_owners.id"), nullable=False, index=True)


class BranchStaff(db.Model):
    __tablename__ = "branch_staff"
    place_id = db.Column(db.ForeignKey("places.id"), primary_key=True)
    owner_id = db.Column(db.ForeignKey("pet_owners.id"), primary_key=True)
    owner = db.relationship(PetOwner)


class Suspension(db.Model):
    __tablename__ = "branch_suspensions"
    place_id = db.Column(db.ForeignKey("places.id"), primary_key=True, autoincrement=False)


class ReviewRequest(db.Model):
    __tablename__ = "review_requests"
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(16), nullable=False)
    status = db.Column(db.String(16), nullable=False, default="pending", index=True)
    owner_id = db.Column(db.ForeignKey("pet_owners.id"), index=True)
    place_id = db.Column(db.ForeignKey("places.id"))
    business_id = db.Column(db.ForeignKey("businesses.id"))
    previous_id = db.Column(db.ForeignKey("review_requests.id"), unique=True)
    pending_key = db.Column(db.String(90), unique=True)
    proposal = db.Column(db.JSON, nullable=False)
    original = db.Column(db.JSON)
    note = db.Column(db.String(1000), nullable=False)
    reason = db.Column(db.String(1000))
    evidence = db.deferred(db.Column(db.LargeBinary))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    applicant = db.relationship(PetOwner)


class ReviewEvent(db.Model):
    __tablename__ = "review_events"
    id = db.Column(db.Integer, primary_key=True)
    request_id = db.Column(db.ForeignKey("review_requests.id"), index=True)
    place_id = db.Column(db.ForeignKey("places.id"), index=True)
    admin_id = db.Column(db.ForeignKey("admin_users.id"))
    owner_id = db.Column(db.ForeignKey("pet_owners.id"))
    action = db.Column(db.String(32), nullable=False)
    reason = db.Column(db.String(1000), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class PlaceType(TimestampMixin, db.Model):
    __tablename__ = "place_types"

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(50), nullable=False, unique=True)
    label = db.Column(db.String(100), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)

    places = db.relationship("Place", back_populates="place_type", lazy="dynamic")
    category = db.relationship(Category, secondary=category_types, uselist=False, active_history=True)

    @classmethod
    def public_filter(cls):
        return db.and_(cls.is_active.is_(True), ~cls.category.has(Category.is_active.is_(False)))


class Place(TimestampMixin, db.Model):
    __tablename__ = "places"
    __table_args__ = (
        db.CheckConstraint(
            "latitude IS NULL OR latitude >= -90 AND latitude <= 90",
            name="ck_places_latitude_range",
        ),
        db.CheckConstraint(
            "longitude IS NULL OR longitude >= -180 AND longitude <= 180",
            name="ck_places_longitude_range",
        ),
        db.Index("ix_places_coordinates", "latitude", "longitude"),
        db.Index("ix_places_visibility", "is_active", "is_public"),
    )

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    place_type_id = db.Column(
        db.Integer, db.ForeignKey("place_types.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    address = db.Column(db.String(240), nullable=True)
    city = db.Column(db.String(100), nullable=True)
    phone = db.Column(db.String(32), nullable=True)
    whatsapp = db.Column(db.String(32), nullable=True)
    booking_url = db.Column(db.String(500), nullable=True)
    opening_hours = db.Column(db.Text, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    is_public = db.Column(db.Boolean, nullable=False, default=True, index=True)
    bookable = db.Column(db.Boolean, nullable=False, default=False)

    place_type = db.relationship("PlaceType", back_populates="places")
    business = db.relationship(
        Business, secondary=business_branches, uselist=False, back_populates="branches", active_history=True,
    )
    offerings = db.relationship(Offering, cascade="all, delete-orphan")

    def validate(self):
        if not self.name or not self.name.strip():
            raise ValueError("Place name is required.")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Latitude and longitude must be provided together.")
        if self.latitude is not None and not -90 <= float(self.latitude) <= 90:
            raise ValueError("Latitude must be between -90 and 90.")
        if self.longitude is not None and not -180 <= float(self.longitude) <= 180:
            raise ValueError("Longitude must be between -180 and 180.")
        if self.booking_url:
            parsed = urlparse(self.booking_url)
            if parsed.scheme != "https" or not parsed.netloc:
                raise ValueError("Booking URL must be a valid HTTPS URL.")
        return self


@db.event.listens_for(Place, "before_insert")
@db.event.listens_for(Place, "before_update")
def validate_place_before_save(mapper, connection, target):
    target.validate()


class ArrivalGuide(db.Model):
    __tablename__ = "arrival_guides"
    place_id = db.Column(db.ForeignKey("places.id"), primary_key=True, autoincrement=False)
    location_digest = db.Column(db.String(64), nullable=False)
    entrance = db.Column(db.String(240), nullable=False)
    parking = db.Column(db.String(240), nullable=False)
    footprint = db.Column(db.JSON)
    evidence = db.Column(db.String(200), nullable=False)
    verified_by = db.Column(db.ForeignKey("admin_users.id"), nullable=False)
    verified_at = db.Column(db.BigInteger, nullable=False)


class BranchAvailability(db.Model):
    __tablename__ = "branch_availability"
    place_id = db.Column(db.ForeignKey("places.id"), primary_key=True, autoincrement=False)
    zone = db.Column(db.String(80), nullable=False)
    weekly = db.Column(db.JSON, nullable=False)
    special = db.Column(db.JSON, nullable=False)
    emergency_capable = db.Column(db.Boolean, nullable=False)
    animals = db.Column(db.JSON, nullable=False)
    accepting = db.Column(db.Boolean)
    source = db.Column(db.String(40))
    confirmed_at = db.Column(db.BigInteger)
    expires_at = db.Column(db.BigInteger)


class BookingPolicy(db.Model):
    __tablename__ = "booking_policies"
    place_id = db.Column(db.ForeignKey("places.id"), primary_key=True, autoincrement=False)
    mode = db.Column(db.String(16), nullable=False)


class BookingSlot(db.Model):
    __tablename__ = "booking_slots"
    __table_args__ = (
        db.CheckConstraint("capacity > 0 AND reserved >= 0 AND reserved <= capacity", name="ck_slot_capacity"),
    )
    place_id = db.Column(db.ForeignKey("places.id"), primary_key=True)
    starts_at = db.Column(db.BigInteger, primary_key=True)
    capacity = db.Column(db.Integer, nullable=False)
    reserved = db.Column(db.Integer, nullable=False, default=0)


class Appointment(db.Model):
    __tablename__ = "appointments"
    __table_args__ = (
        db.UniqueConstraint("place_id", "external_id", name="uq_clinic_reference"),
    )
    id = db.Column(db.String(32), primary_key=True)
    place_id = db.Column(db.ForeignKey("places.id"), nullable=False, index=True)
    owner_id = db.Column(db.ForeignKey("pet_owners.id"), nullable=False, index=True)
    mode = db.Column(db.String(16), nullable=False)
    starts_at = db.Column(db.BigInteger, nullable=False)
    state = db.Column(db.String(16), nullable=False)
    revision = db.Column(db.Integer, nullable=False, default=1)
    request_key = db.Column(db.String(32), nullable=False)
    pending_action = db.Column(db.String(16))
    target_start = db.Column(db.BigInteger)
    external_id = db.Column(db.String(100))
    clinic_version = db.Column(db.BigInteger, nullable=False, default=0)
    place = db.relationship(Place)
    owner = db.relationship(PetOwner)


class AppointmentHistory(db.Model):
    __tablename__ = "appointment_history"
    id = db.Column(db.Integer, primary_key=True)
    appointment_id = db.Column(db.ForeignKey("appointments.id"), nullable=False, index=True)
    actor = db.Column(db.String(40), nullable=False)
    action = db.Column(db.String(24), nullable=False)
    state = db.Column(db.String(16), nullable=False)
    starts_at = db.Column(db.BigInteger, nullable=False)
    request_key = db.Column(db.String(32), unique=True)
    event_key = db.Column(db.String(130), unique=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class VisitReview(db.Model):
    __tablename__ = "visit_reviews"
    __table_args__ = (
        db.CheckConstraint("rating BETWEEN 1 AND 5", name="ck_visit_rating"),
    )
    id = db.Column(db.String(32), primary_key=True)
    appointment_id = db.Column(db.ForeignKey("appointments.id"), nullable=False, unique=True)
    appointment = db.relationship(Appointment)
    rating = db.Column(db.Integer, nullable=False)
    body = db.Column(db.String(1500), nullable=False)
    response = db.Column(db.String(1500))
    response_hidden = db.Column(db.Boolean, nullable=False, default=False)
    hidden = db.Column(db.Boolean, nullable=False, default=False)
    reported = db.Column(db.Boolean, nullable=False, default=False)
    appeal = db.Column(db.String(12), nullable=False, default="none")
    revision = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __mapper_args__ = {"version_id_col": revision, "version_id_generator": False}


class VisitReviewEvent(db.Model):
    __tablename__ = "visit_review_events"
    __table_args__ = (
        db.UniqueConstraint("review_id", "revision", name="uq_visit_review_revision"),
    )
    id = db.Column(db.Integer, primary_key=True)
    review_id = db.Column(db.ForeignKey("visit_reviews.id"), nullable=False)
    revision = db.Column(db.Integer, nullable=False)
    owner_id = db.Column(db.ForeignKey("pet_owners.id"))
    admin_id = db.Column(db.ForeignKey("admin_users.id"))
    action = db.Column(db.String(24), nullable=False)
    note = db.Column(db.String(1500), nullable=False)
    rating = db.Column(db.Integer)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class BusinessMetric(db.Model):
    __tablename__ = "business_metrics"
    __table_args__ = (
        db.Index("ix_metric_business_day_branch", "business_id", "day", "place_id"),
    )
    digest = db.Column(db.String(64), primary_key=True)
    business_id = db.Column(db.ForeignKey("businesses.id"), nullable=False)
    place_id = db.Column(db.ForeignKey("places.id"), nullable=False)
    day = db.Column(db.Date, nullable=False)
    kind = db.Column(db.String(24), nullable=False)
    source = db.Column(db.String(16), nullable=False)


class SandboxSubscription(db.Model):
    __tablename__ = "sandbox_subscriptions"
    business_id = db.Column(db.ForeignKey("businesses.id"), primary_key=True, autoincrement=False)
    starts_at = db.Column(db.BigInteger, nullable=False)
    expires_at = db.Column(db.BigInteger, nullable=False)
    cancelled = db.Column(db.Boolean, nullable=False, default=False)
    sponsored_place_id = db.Column(db.ForeignKey("places.id"), index=True)
    admin_id = db.Column(db.ForeignKey("admin_users.id"), nullable=False)


class GeocoderCache(db.Model):
    __tablename__ = "geocoder_cache"

    query_key = db.Column(db.String(160), primary_key=True)
    results_json = db.Column(db.Text, nullable=False)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class RateLimitBucket(db.Model):
    __tablename__ = "rate_limit_buckets"

    limiter_key = db.Column(db.String(100), primary_key=True)
    window_started = db.Column(db.DateTime(timezone=True), nullable=False)
    request_count = db.Column(db.Integer, nullable=False, default=0)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
