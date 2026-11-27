from decimal import Decimal

from app.extensions import db
from app.models import Charge, log_activity
from app.utils.finance import to_decimal
from app.utils.tenant import get_current_tenant_id


def _find_existing_charge(clinic_id, reference_type: str, reference_id: int):
    return Charge.query.filter_by(
        clinic_id=clinic_id,
        reference_type=reference_type,
        reference_id=reference_id,
    ).first()


def create_charge_from_appointment(appointment, created_by=None):
    """Idempotently capture consultation fee when an appointment is completed."""
    if not appointment or not appointment.id:
        return None

    clinic_id = appointment.clinic_id or get_current_tenant_id()
    existing = _find_existing_charge(clinic_id, 'Appointment', appointment.id)
    if existing:
        return existing

    apt_type = appointment.appointment_type
    unit_price = to_decimal(apt_type.base_fee if apt_type else Decimal('0.00'))
    desc = f"Consultation: {apt_type.name}" if apt_type else f"Consultation (Appointment #{appointment.id})"
    owner_id = appointment.pet.owner_id if appointment.pet else None

    charge = Charge(
        clinic_id=clinic_id,
        owner_id=owner_id,
        pet_id=appointment.pet_id,
        appointment_id=appointment.id,
        description=desc[:200],
        item_type='Consultation',
        quantity=1,
        unit_price=unit_price,
        reference_type='Appointment',
        reference_id=appointment.id,
        status='Pending',
        created_by=created_by,
    )
    db.session.add(charge)
    db.session.flush()
    log_activity('CREATE', 'Charge', charge.id, f'Captured consultation charge ({unit_price:.2f}) for Appointment #{appointment.id}')
    return charge


def create_charge_from_dispense(
    stock_movement,
    medicine,
    batch=None,
    pet=None,
    appointment_id=None,
    created_by=None,
):
    """Idempotently capture pharmacy dispense charge in the same transaction as StockMovement."""
    if not stock_movement or not stock_movement.id or not medicine:
        return None

    clinic_id = medicine.clinic_id or get_current_tenant_id()
    existing = _find_existing_charge(clinic_id, 'StockMovement', stock_movement.id)
    if existing:
        return existing

    raw_price = None
    if batch is not None and getattr(batch, 'selling_price', None) is not None:
        raw_price = batch.selling_price
    if raw_price is None:
        raw_price = medicine.base_price
    unit_price = to_decimal(raw_price)

    desc = f"{medicine.name}" + (f" ({medicine.strength})" if medicine.strength else "")
    owner_id = pet.owner_id if pet else None
    pet_id = pet.id if pet else None

    charge = Charge(
        clinic_id=clinic_id,
        owner_id=owner_id,
        pet_id=pet_id,
        appointment_id=appointment_id,
        description=desc[:200],
        item_type='Pharmacy',
        quantity=int(stock_movement.quantity or 1),
        unit_price=unit_price,
        reference_type='StockMovement',
        reference_id=stock_movement.id,
        status='Pending',
        created_by=created_by,
    )
    db.session.add(charge)
    db.session.flush()
    log_activity('CREATE', 'Charge', charge.id, f'Captured pharmacy charge {charge.quantity}x {medicine.name} @ {unit_price:.2f}')
    return charge


def create_charge_from_lab_order_item(lab_order_item, created_by=None):
    """Idempotently capture diagnostic lab test charge when a LabOrderItem is ordered."""
    if not lab_order_item or not lab_order_item.id:
        return None

    order = lab_order_item.lab_order
    test = lab_order_item.lab_test
    if not order or not test:
        return None

    clinic_id = order.clinic_id or get_current_tenant_id()
    existing = _find_existing_charge(clinic_id, 'LabOrderItem', lab_order_item.id)
    if existing:
        return existing

    unit_price = to_decimal(test.base_price)
    owner_id = order.pet.owner_id if order.pet else None

    charge = Charge(
        clinic_id=clinic_id,
        owner_id=owner_id,
        pet_id=order.pet_id,
        appointment_id=None,
        description=f"Lab: {test.name}"[:200],
        item_type='Laboratory',
        quantity=1,
        unit_price=unit_price,
        reference_type='LabOrderItem',
        reference_id=lab_order_item.id,
        status='Pending',
        created_by=created_by,
    )
    db.session.add(charge)
    db.session.flush()
    log_activity('CREATE', 'Charge', charge.id, f'Captured lab charge ({unit_price:.2f}) for LabOrderItem #{lab_order_item.id}')
    return charge


def cancel_pending_charge(reference_type: str, reference_id: int, clinic_id=None):
    """Cancel a Pending charge when its source event is cancelled; ignore if already Billed."""
    cid = clinic_id or get_current_tenant_id()
    charge = _find_existing_charge(cid, reference_type, reference_id)
    if not charge or charge.status != 'Pending':
        return None
    charge.status = 'Cancelled'
    log_activity('UPDATE', 'Charge', charge.id, f'Cancelled pending charge for {reference_type} #{reference_id}')
    return charge
