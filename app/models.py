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
    username = db.Column(db.String(80), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    last_login_at = db.Column(db.DateTime(timezone=True), nullable=True)

    def set_password(self, password):
        if not password or len(password) < 12:
            raise ValueError("Admin passwords must be at least 12 characters long.")
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return bool(self.password_hash) and check_password_hash(self.password_hash, password)


class PlaceType(TimestampMixin, db.Model):
    __tablename__ = "place_types"

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(50), nullable=False, unique=True, index=True)
    label = db.Column(db.String(100), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)

    places = db.relationship("Place", back_populates="place_type", lazy="dynamic")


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
