"""Clinic-managed values used by select fields and filters."""
from app.extensions import db
from app.models.base import TimestampMixin

DEFAULT_PHARMACY_CATEGORIES = (
    'Antibiotic', 'Analgesic', 'Anti-inflammatory', 'Vaccine', 'Supplement',
    'Antiparasitic', 'Dermatological', 'Other',
)


class LookupOption(TimestampMixin, db.Model):
    __tablename__ = 'lookup_options'
    __table_args__ = (
        db.UniqueConstraint('clinic_id', 'kind', 'name', name='uq_lookup_option_clinic_kind_name'),
        db.Index('ix_lookup_option_clinic_kind', 'clinic_id', 'kind'),
    )

    id = db.Column(db.Integer, primary_key=True)
    clinic_id = db.Column(db.Integer, db.ForeignKey('clinics.id'), nullable=False, index=True)
    kind = db.Column(db.String(40), nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    clinic = db.relationship('Clinic', backref=db.backref('lookup_options', lazy='dynamic'))
    creator = db.relationship('User', foreign_keys=[created_by])

    def __repr__(self):
        return f'<LookupOption {self.kind}: {self.name}>'
