try:
    from datetime import UTC, datetime
except ImportError:
    from datetime import datetime, timezone
    UTC = timezone.utc
from decimal import Decimal

from app.extensions import db
from app.models.base import SoftDeleteMixin, TenantMixin, TimestampMixin


class Invoice(TenantMixin, SoftDeleteMixin, TimestampMixin, db.Model):
    __tablename__ = 'invoices'
    __table_args__ = (
        db.UniqueConstraint('clinic_id', 'invoice_number', name='uq_invoice_clinic_number'),
    )

    id = db.Column(db.Integer, primary_key=True)
    invoice_number = db.Column(db.String(30), nullable=False)
    owner_id = db.Column(db.Integer, db.ForeignKey('owners.id'), nullable=False)
    pet_id = db.Column(db.Integer, db.ForeignKey('pets.id'))
    appointment_id = db.Column(db.Integer, db.ForeignKey('appointments.id'))
    issue_date = db.Column(db.DateTime, default=lambda: datetime.now(UTC))
    due_date = db.Column(db.Date)
    subtotal = db.Column(db.Numeric(12, 2), default=0.00, nullable=False)
    tax_amount = db.Column(db.Numeric(12, 2), default=0.00, nullable=False)
    tax_manual = db.Column(db.Boolean, default=False, nullable=False)
    discount_amount = db.Column(db.Numeric(12, 2), default=0.00, nullable=False)
    total_amount = db.Column(db.Numeric(12, 2), default=0.00, nullable=False)
    paid_amount = db.Column(db.Numeric(12, 2), default=0.00, nullable=False)
    status = db.Column(db.String(20), default='Draft')
    invoice_type = db.Column(db.String(20), default='Standard', nullable=False)
    parent_invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=True)
    notes = db.Column(db.Text)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    doctor_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    receipt_pdf_path = db.Column(db.String(255))
    receipt_generated_at = db.Column(db.DateTime)
    is_void = db.Column(db.Boolean, default=False)
    void_reason = db.Column(db.Text)
    voided_at = db.Column(db.DateTime)
    voided_by = db.Column(db.Integer, db.ForeignKey('users.id'))

    clinic = db.relationship('Clinic', backref=db.backref('invoices', lazy='dynamic'))
    owner = db.relationship('Owner', backref=db.backref('invoices', lazy='dynamic'))
    pet = db.relationship('Pet', backref=db.backref('invoices', lazy='dynamic'))
    doctor = db.relationship('User', foreign_keys=[doctor_id], backref=db.backref('doctor_invoices', lazy='dynamic'))
    voided_by_user = db.relationship('User', foreign_keys=[voided_by])
    items = db.relationship('InvoiceItem', backref='invoice', lazy='dynamic',
                            cascade='all, delete-orphan')
    payments = db.relationship('Payment', backref='invoice', lazy='dynamic',
                               cascade='all, delete-orphan')

    @property
    def balance_due(self):
        total = self.total_amount if self.total_amount is not None else Decimal('0.00')
        paid = self.paid_amount if self.paid_amount is not None else Decimal('0.00')
        return total - paid

    def __repr__(self):
        return f'<Invoice {self.invoice_number}>'


class InvoiceItem(TimestampMixin, db.Model):
    __tablename__ = 'invoice_items'

    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=False)
    description = db.Column(db.String(200), nullable=False)
    item_type = db.Column(db.String(50))
    quantity = db.Column(db.Integer, default=1)
    unit_price = db.Column(db.Numeric(12, 2), nullable=False)
    discount = db.Column(db.Numeric(12, 2), default=0.00)
    total_price = db.Column(db.Numeric(12, 2), nullable=False)
    reference_type = db.Column(db.String(50))
    reference_id = db.Column(db.Integer)

    def __repr__(self):
        return f'<InvoiceItem {self.description}>'


class Payment(SoftDeleteMixin, TimestampMixin, db.Model):
    __tablename__ = 'payments'

    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=False)
    payment_method_id = db.Column(db.Integer, db.ForeignKey('payment_methods.id'))
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    payment_date = db.Column(db.DateTime, default=lambda: datetime.now(UTC))
    transaction_reference = db.Column(db.String(100))
    status = db.Column(db.String(20), default='Completed')
    received_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    notes = db.Column(db.Text)

    method = db.relationship('PaymentMethod', backref=db.backref('payments', lazy='dynamic'))

    def __repr__(self):
        return f'<Payment {self.id} - {self.amount}>'


class PaymentMethod(TimestampMixin, db.Model):
    __tablename__ = 'payment_methods'

    id = db.Column(db.Integer, primary_key=True)
    clinic_id = db.Column(db.Integer, db.ForeignKey('clinics.id'), nullable=True)
    name = db.Column(db.String(50), nullable=False)
    description = db.Column(db.String(200))
    is_active = db.Column(db.Boolean, default=True)

    clinic = db.relationship('Clinic', backref=db.backref('payment_methods', lazy='dynamic'))

    def __repr__(self):
        return f'<PaymentMethod {self.name}>'


class Charge(TenantMixin, SoftDeleteMixin, TimestampMixin, db.Model):
    """Billable clinical charge captured from an appointment, dispense, or lab order."""
    __tablename__ = 'charges'
    __table_args__ = (
        db.UniqueConstraint('clinic_id', 'reference_type', 'reference_id', name='uq_charge_clinic_ref'),
    )

    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey('owners.id'), nullable=True)
    pet_id = db.Column(db.Integer, db.ForeignKey('pets.id'), nullable=True)
    appointment_id = db.Column(db.Integer, db.ForeignKey('appointments.id'), nullable=True)
    description = db.Column(db.String(200), nullable=False)
    item_type = db.Column(db.String(50), nullable=False)
    quantity = db.Column(db.Integer, default=1, nullable=False)
    unit_price = db.Column(db.Numeric(12, 2), nullable=False)
    reference_type = db.Column(db.String(50), nullable=False)
    reference_id = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(20), default='Pending', nullable=False)  # Pending, Billed, Cancelled
    invoice_item_id = db.Column(db.Integer, db.ForeignKey('invoice_items.id'), nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    owner = db.relationship('Owner', backref=db.backref('charges', lazy='dynamic'))
    pet = db.relationship('Pet', backref=db.backref('charges', lazy='dynamic'))
    appointment = db.relationship('Appointment', backref=db.backref('charges', lazy='dynamic'))
    invoice_item = db.relationship('InvoiceItem', backref=db.backref('charge', uselist=False))

    @property
    def line_total(self):
        qty = int(self.quantity or 0)
        price = self.unit_price if self.unit_price is not None else Decimal('0.00')
        return (Decimal(qty) * price).quantize(Decimal('0.01'))

    def __repr__(self):
        return f'<Charge {self.reference_type}:{self.reference_id} ({self.status})>'


class OwnerCredit(TenantMixin, TimestampMixin, db.Model):
    """Advance / overpayment credit ledger per owner."""
    __tablename__ = 'owner_credits'

    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey('owners.id'), nullable=False)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=True)
    payment_id = db.Column(db.Integer, db.ForeignKey('payments.id'), nullable=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)  # +ve added, -ve applied
    reason = db.Column(db.String(200))
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    owner = db.relationship('Owner', backref=db.backref('credit_entries', lazy='dynamic'))

    def __repr__(self):
        return f'<OwnerCredit Owner:{self.owner_id} {self.amount}>'
