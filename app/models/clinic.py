try:
    from datetime import UTC, datetime
except ImportError:
    from datetime import datetime, timezone
    UTC = timezone.utc

from math import asin, cos, radians, sin, sqrt

from sqlalchemy.orm import validates

from app.extensions import db
from app.models.base import SoftDeleteMixin, TenantMixin, TimestampMixin


class Clinic(SoftDeleteMixin, TimestampMixin, db.Model):
    __tablename__ = 'clinics'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    address = db.Column(db.String(200))
    city = db.Column(db.String(100))
    phone = db.Column(db.String(20))
    email = db.Column(db.String(120))
    license_number = db.Column(db.String(50))
    opening_time = db.Column(db.Time)
    closing_time = db.Column(db.Time)
    is_active = db.Column(db.Boolean, default=True)
    currency = db.Column(db.String(10), default='PKR', nullable=False)
    tax_rate = db.Column(db.Numeric(5, 2), default=16.00, nullable=False)
    invoice_sequence = db.Column(db.Integer, default=0, nullable=False)
    logo_filename = db.Column(db.String(255), nullable=True)
    invoice_prefix = db.Column(db.String(20), default='INV-', nullable=False)
    receipt_footer = db.Column(db.Text, nullable=True)
    appointment_slot_length = db.Column(db.Integer, default=30, nullable=False)
    appointment_buffer_minutes = db.Column(db.Integer, default=0, nullable=False)
    cancellation_notice_hours = db.Column(db.Integer, default=0, nullable=False)
    working_hours_start = db.Column(db.Time, nullable=True)
    working_hours_end = db.Column(db.Time, nullable=True)
    # Public discovery location (Find a Clinic map). Nullable: a clinic
    # only appears on the map once real coordinates are set (admin pin
    # picker or `flask geocode-clinics`); never fake a pin.
    latitude = db.Column(db.Float, nullable=True, index=True)
    longitude = db.Column(db.Float, nullable=True, index=True)
    # Map categories: which pets this clinic serves on Find a Clinic,
    # and whether it is a 24/7 emergency clinic. Used by the public
    # map filters/pins and the /api/map/clinics feed for other sites.
    species_served = db.Column(db.String(10), default='both', nullable=False)
    emergency_24_7 = db.Column(db.Boolean, default=False, nullable=False)
    # Clinic's own Google review link (set by admin; never invented).
    google_review_url = db.Column(db.String(500), nullable=True)
    allow_admin_as_doctor = db.Column(db.Boolean, default=False, nullable=False)
    strict_schedule_mode = db.Column(db.Boolean, default=False, nullable=False)

    # SaaS Subscription & Quotas
    subscription_plan = db.Column(db.String(30), default='Trial', nullable=False)
    subscription_status = db.Column(db.String(30), default='trialing', nullable=False)  # trialing, active, expired, suspended
    trial_ends_at = db.Column(db.DateTime, nullable=True)
    subscription_ends_at = db.Column(db.DateTime, nullable=True)
    max_pets = db.Column(db.Integer, nullable=True, default=None)
    max_users = db.Column(db.Integer, nullable=True, default=None)

    @validates('species_served')
    def _validate_species(self, key, value):
        value = (value or 'both').lower()
        if value not in ('cats', 'dogs', 'both'):
            raise ValueError('species_served must be cats, dogs or both.')
        return value

    @validates('latitude')
    def _validate_latitude(self, key, value):
        if value is not None and not -90.0 <= float(value) <= 90.0:
            raise ValueError('Latitude must be between -90 and 90.')
        return value

    @validates('longitude')
    def _validate_longitude(self, key, value):
        if value is not None and not -180.0 <= float(value) <= 180.0:
            raise ValueError('Longitude must be between -180 and 180.')
        return value

    @property
    def has_coordinates(self) -> bool:
        return self.latitude is not None and self.longitude is not None

    def distance_from(self, lat: float, lng: float) -> float:
        """Haversine distance in km from (lat, lng); inf if unlocated."""
        if not self.has_coordinates:
            return float('inf')
        dlat = radians(self.latitude - lat)
        dlng = radians(self.longitude - lng)
        a = (sin(dlat / 2) ** 2
             + cos(radians(lat)) * cos(radians(self.latitude)) * sin(dlng / 2) ** 2)
        return 2 * 6371.0 * asin(sqrt(a))

    departments = db.relationship('Department', backref='clinic', lazy='dynamic')
    rooms = db.relationship('Room', backref='clinic', lazy='dynamic')

    def is_subscription_active(self) -> bool:
        """Verify whether this clinic has valid active access (either within trial or active paid plan)."""
        if not self.is_active or self.subscription_status in ('suspended', 'cancelled'):
            return False

        now = datetime.now(UTC)
        if self.subscription_status == 'trialing':
            if self.trial_ends_at is None:
                return True
            trial_end = self.trial_ends_at if self.trial_ends_at.tzinfo else self.trial_ends_at.replace(tzinfo=UTC)
            return now <= trial_end

        if self.subscription_status == 'active':
            if self.subscription_ends_at is None:
                return True
            sub_end = self.subscription_ends_at if self.subscription_ends_at.tzinfo else self.subscription_ends_at.replace(tzinfo=UTC)
            return now <= sub_end

        return False

    @property
    def effective_max_pets(self) -> int:
        if self.max_pets is not None:
            return self.max_pets
        from app.utils.plans import get_plan_spec
        return get_plan_spec(self.subscription_plan)['max_pets']

    @property
    def effective_max_users(self) -> int:
        if self.max_users is not None:
            return self.max_users
        from app.utils.plans import get_plan_spec
        return get_plan_spec(self.subscription_plan)['max_users']

    def can_add_pet(self, current_pet_count: int) -> bool:
        """Check if clinic has remaining pet quota."""
        return current_pet_count < self.effective_max_pets

    def can_add_user(self, current_user_count: int) -> bool:
        """Check if clinic has remaining staff user quota."""
        return current_user_count < self.effective_max_users

    def __repr__(self):
        return f'<Clinic {self.name}>'


class Department(SoftDeleteMixin, TimestampMixin, db.Model):
    __tablename__ = 'departments'

    id = db.Column(db.Integer, primary_key=True)
    clinic_id = db.Column(db.Integer, db.ForeignKey('clinics.id'), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text)
    head_doctor_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    is_active = db.Column(db.Boolean, default=True)

    rooms = db.relationship('Room', backref='department', lazy='dynamic')

    def __repr__(self):
        return f'<Department {self.name}>'


class Room(SoftDeleteMixin, TimestampMixin, db.Model):
    __tablename__ = 'rooms'

    id = db.Column(db.Integer, primary_key=True)
    clinic_id = db.Column(db.Integer, db.ForeignKey('clinics.id'), nullable=False)
    department_id = db.Column(db.Integer, db.ForeignKey('departments.id'))
    room_number = db.Column(db.String(20), nullable=False)
    room_type = db.Column(db.String(50))
    is_available = db.Column(db.Boolean, default=True)
    capacity = db.Column(db.Integer, default=1)

    def __repr__(self):
        return f'<Room {self.room_number}>'


class DoctorSchedule(SoftDeleteMixin, TimestampMixin, db.Model):
    __tablename__ = 'doctor_schedules'

    id = db.Column(db.Integer, primary_key=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    clinic_id = db.Column(db.Integer, db.ForeignKey('clinics.id'), nullable=False)
    day_of_week = db.Column(db.Integer, nullable=False)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    max_appointments = db.Column(db.Integer, default=20)
    is_available = db.Column(db.Boolean, default=True)

    doctor = db.relationship('User', backref='schedules', foreign_keys=[doctor_id])
    clinic = db.relationship('Clinic', backref='doctor_schedules')

    def __repr__(self):
        return f'<DoctorSchedule doctor={self.doctor_id} day={self.day_of_week}>'


class ClinicService(SoftDeleteMixin, TimestampMixin, db.Model):
    __tablename__ = 'clinic_services'

    id = db.Column(db.Integer, primary_key=True)
    clinic_id = db.Column(db.Integer, db.ForeignKey('clinics.id'), nullable=False, index=True)
    name = db.Column(db.String(100), nullable=False)
    code = db.Column(db.String(30))
    category = db.Column(db.String(50), nullable=False, index=True)  # Consultation, Vaccination, Surgery, Grooming, Boarding, Laboratory, Other
    price = db.Column(db.Numeric(12, 2), default=0.00, nullable=False)
    description = db.Column(db.Text)
    duration_minutes = db.Column(db.Integer, default=30)
    is_active = db.Column(db.Boolean, default=True, nullable=False)

    clinic = db.relationship('Clinic', backref=db.backref('services', lazy='dynamic'))

    def __repr__(self):
        return f'<ClinicService {self.name} ({self.category}) - PKR {self.price}>'


class DoctorLeave(TenantMixin, SoftDeleteMixin, TimestampMixin, db.Model):
    __tablename__ = 'doctor_leaves'

    id = db.Column(db.Integer, primary_key=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    start_date = db.Column(db.Date, nullable=False, index=True)
    end_date = db.Column(db.Date, nullable=False, index=True)
    reason = db.Column(db.String(255))
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'))

    doctor = db.relationship('User', foreign_keys=[doctor_id], backref=db.backref('leaves', lazy='dynamic'))
    creator = db.relationship('User', foreign_keys=[created_by])

    def __repr__(self):
        return f'<DoctorLeave doctor={self.doctor_id} {self.start_date}..{self.end_date}>'


EXCEPTION_TYPE_CHOICES = [
    ('full_day_leave', 'Full-Day Leave'),
    ('partial_day_leave', 'Partial-Day Leave'),
    ('emergency_unavailable', 'Emergency Unavailability'),
    ('extra_hours', 'Extra Working Hours'),
    ('custom_hours', 'Temporary Working-Hour Change'),
    ('extra_break', 'Additional Break Period'),
    ('slot_block', 'Specific Time-Slot Block'),
    ('public_holiday', 'Public Holiday (Clinic-Wide)'),
    ('clinic_closure', 'Clinic-Wide Closure'),
]

CLINIC_WIDE_EXCEPTION_TYPES = {'public_holiday', 'clinic_closure'}
TIMED_REQUIRED_EXCEPTION_TYPES = {
    'partial_day_leave',
    'extra_hours',
    'custom_hours',
    'extra_break',
    'slot_block',
}
BLOCKING_EXCEPTION_TYPES = {
    'full_day_leave',
    'partial_day_leave',
    'emergency_unavailable',
    'extra_break',
    'slot_block',
    'public_holiday',
    'clinic_closure',
    'custom_hours',
}


class DoctorScheduleException(TenantMixin, SoftDeleteMixin, TimestampMixin, db.Model):
    __tablename__ = 'doctor_schedule_exceptions'

    id = db.Column(db.Integer, primary_key=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)
    exception_type = db.Column(db.String(30), nullable=False, index=True)
    start_date = db.Column(db.Date, nullable=False, index=True)
    end_date = db.Column(db.Date, nullable=False, index=True)
    start_time = db.Column(db.Time, nullable=True)
    end_time = db.Column(db.Time, nullable=True)
    reason = db.Column(db.String(255), nullable=True)
    status = db.Column(db.String(20), default='Approved', nullable=False, index=True)
    requested_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    reviewed_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    review_notes = db.Column(db.String(255), nullable=True)

    doctor = db.relationship('User', foreign_keys=[doctor_id], backref=db.backref('schedule_exceptions', lazy='dynamic'))
    requester = db.relationship('User', foreign_keys=[requested_by])
    reviewer = db.relationship('User', foreign_keys=[reviewed_by])

    @property
    def is_clinic_wide(self) -> bool:
        return self.doctor_id is None or self.exception_type in CLINIC_WIDE_EXCEPTION_TYPES

    @property
    def type_label(self) -> str:
        return dict(EXCEPTION_TYPE_CHOICES).get(self.exception_type, self.exception_type)

    def __repr__(self):
        return f'<DoctorScheduleException {self.exception_type} doc={self.doctor_id} {self.start_date}..{self.end_date} [{self.status}]>'


