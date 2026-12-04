try:
    from datetime import UTC, datetime
except ImportError:
    from datetime import datetime, timezone
    UTC = timezone.utc

from app.extensions import db
from app.models.base import SoftDeleteMixin, TenantMixin, TimestampMixin


class AppointmentType(SoftDeleteMixin, TimestampMixin, db.Model):
    __tablename__ = 'appointment_types'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text)
    duration_minutes = db.Column(db.Integer, default=30)
    base_fee = db.Column(db.Numeric(12, 2), default=0.00)
    required_specialization = db.Column(db.String(100), nullable=True)

    appointments = db.relationship('Appointment', back_populates='appointment_type', lazy='dynamic')

    def __repr__(self):
        return f'<AppointmentType {self.name}>'


class Appointment(SoftDeleteMixin, TimestampMixin, db.Model):
    __tablename__ = 'appointments'

    id = db.Column(db.Integer, primary_key=True)
    pet_id = db.Column(db.Integer, db.ForeignKey('pets.id'), nullable=False)
    doctor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    clinic_id = db.Column(db.Integer, db.ForeignKey('clinics.id'), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey('rooms.id'))
    appointment_type_id = db.Column(db.Integer, db.ForeignKey('appointment_types.id'), nullable=False)
    appointment_date = db.Column(db.Date, nullable=False)
    appointment_time = db.Column(db.Time, nullable=False)
    duration_minutes = db.Column(db.Integer, default=30, nullable=False)
    start_at = db.Column(db.DateTime, index=True)
    end_at = db.Column(db.DateTime, index=True)
    status = db.Column(db.String(20), default='Scheduled')
    needs_reassignment = db.Column(db.Boolean, default=False, nullable=False)
    is_override = db.Column(db.Boolean, default=False, nullable=False)
    override_reason = db.Column(db.String(255))
    cancelled_at = db.Column(db.DateTime, nullable=True)
    cancelled_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    cancellation_reason = db.Column(db.String(255), nullable=True)
    reason = db.Column(db.Text)
    notes = db.Column(db.Text)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'))

    pet = db.relationship('Pet', back_populates='appointments')
    doctor = db.relationship('User', foreign_keys=[doctor_id], backref=db.backref('doctor_appointments', lazy='dynamic'))
    clinic = db.relationship('Clinic', backref=db.backref('appointments', lazy='dynamic'))
    room = db.relationship('Room', backref=db.backref('appointments', lazy='dynamic'))
    appointment_type = db.relationship('AppointmentType', back_populates='appointments')
    creator = db.relationship('User', foreign_keys=[created_by], backref=db.backref('created_appointments', lazy='dynamic'))
    canceller = db.relationship('User', foreign_keys=[cancelled_by])
    status_history = db.relationship('AppointmentStatusHistory', back_populates='appointment', lazy='dynamic', order_by='AppointmentStatusHistory.changed_at.desc()')
    medical_records = db.relationship('MedicalRecord', back_populates='appointment', lazy='dynamic')
    queue_token = db.relationship('QueueToken', back_populates='appointment', uselist=False)

    def __repr__(self):
        return f'<Appointment {self.id} - {self.status}>'


class AppointmentStatusHistory(db.Model):
    __tablename__ = 'appointment_status_history'

    id = db.Column(db.Integer, primary_key=True)
    appointment_id = db.Column(db.Integer, db.ForeignKey('appointments.id'), nullable=False)
    old_status = db.Column(db.String(20))
    new_status = db.Column(db.String(20), nullable=False)
    changed_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    changed_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC))
    notes = db.Column(db.Text)

    appointment = db.relationship('Appointment', back_populates='status_history')
    user = db.relationship('User', backref=db.backref('status_changes', lazy='dynamic'))

    def __repr__(self):
        return f'<AppointmentStatusHistory {self.old_status} -> {self.new_status}>'


class QueueToken(TimestampMixin, db.Model):
    __tablename__ = 'queue_tokens'
    __table_args__ = (
        db.UniqueConstraint('clinic_id', 'token_date', 'token_number', name='uq_queue_token_clinic_date_num'),
    )

    id = db.Column(db.Integer, primary_key=True)
    clinic_id = db.Column(db.Integer, db.ForeignKey('clinics.id'), index=True)
    appointment_id = db.Column(db.Integer, db.ForeignKey('appointments.id'), nullable=False)
    token_date = db.Column(db.Date, index=True)
    token_number = db.Column(db.String(10), nullable=False)
    issued_at = db.Column(db.DateTime, default=lambda: datetime.now(UTC))
    called_at = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)
    status = db.Column(db.String(20), default='Waiting')
    counter_number = db.Column(db.String(10))

    appointment = db.relationship('Appointment', back_populates='queue_token')

    def __repr__(self):
        return f'<QueueToken {self.token_number} - {self.status}>'


class PatientNotification(TenantMixin, TimestampMixin, db.Model):
    __tablename__ = 'patient_notifications'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)
    owner_id = db.Column(db.Integer, db.ForeignKey('owners.id'), nullable=True, index=True)
    appointment_id = db.Column(db.Integer, db.ForeignKey('appointments.id'), nullable=True, index=True)
    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.Text, nullable=False)
    channel = db.Column(db.String(20), default='in_app', nullable=False)  # in_app, email
    status = db.Column(db.String(20), default='pending', nullable=False, index=True)  # pending, sent, failed, read
    error_message = db.Column(db.String(255), nullable=True)
    read_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship('User', foreign_keys=[user_id])
    owner = db.relationship('Owner', foreign_keys=[owner_id])
    appointment = db.relationship('Appointment', foreign_keys=[appointment_id])

    def __repr__(self):
        return f'<PatientNotification {self.id} {self.channel}:{self.status}>'


class AppointmentRescheduleRequest(TenantMixin, TimestampMixin, db.Model):
    __tablename__ = 'appointment_reschedule_requests'

    id = db.Column(db.Integer, primary_key=True)
    appointment_id = db.Column(db.Integer, db.ForeignKey('appointments.id'), nullable=False, index=True)
    exception_id = db.Column(db.Integer, db.ForeignKey('doctor_schedule_exceptions.id'), nullable=True)
    reason = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(30), default='Pending_Patient', nullable=False, index=True)
    # Statuses: Pending_Patient, Rescheduled, Declined, Resolved_By_Staff
    patient_response_note = db.Column(db.String(255), nullable=True)
    resolved_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    resolved_at = db.Column(db.DateTime, nullable=True)

    appointment = db.relationship('Appointment', backref=db.backref('reschedule_requests', lazy='dynamic'))
    exception = db.relationship('DoctorScheduleException', foreign_keys=[exception_id])
    resolver = db.relationship('User', foreign_keys=[resolved_by])

    def __repr__(self):
        return f'<AppointmentRescheduleRequest apt={self.appointment_id} [{self.status}]>'
