from decimal import Decimal

from app.extensions import db
from app.models import (
    Clinic,
    Invoice,
    InvoiceItem,
    Owner,
    Payment,
    PaymentMethod,
    Pet,
    Role,
    Species,
    User,
    UserRole,
)
from app.utils.finance import recalculate_invoice


def _login_as(client, user):
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user.id)
        sess['_fresh'] = True


def _make_user(clinic_id, username, role_name='Receptionist'):
    role = Role.query.filter_by(name=role_name).first()
    if not role:
        role = Role(name=role_name, description=role_name)
        db.session.add(role)
        db.session.flush()
    user = User(
        username=username,
        email=f'{username}@example.com',
        first_name=username,
        last_name='Tester',
        clinic_id=clinic_id,
        is_active=True,
    )
    user.set_password('Secret@123')
    db.session.add(user)
    db.session.flush()
    db.session.add(UserRole(user_id=user.id, role_id=role.id))
    return user


def test_phase1_billing_bug_regressions(app, client):
    with app.app_context():
        c1 = Clinic(name='Clinic A', currency='PKR', tax_rate=Decimal('10.00'), is_active=True)
        c2 = Clinic(name='Clinic B', currency='PKR', tax_rate=Decimal('10.00'), is_active=True)
        sp = Species(name='Cat')
        db.session.add_all([c1, c2, sp])
        db.session.flush()

        staff1 = _make_user(c1.id, 'staff_b1', 'Receptionist')
        user_a = _make_user(c1.id, 'owner_a', 'User')
        o1 = Owner(first_name='Ali', last_name='A', phone='03001110001', email='owner_a@example.com', clinic_id=c1.id)
        o_other = Owner(first_name='Other', last_name='A', phone='03001110002', email='other_a@example.com', clinic_id=c1.id)
        o2 = Owner(first_name='Bob', last_name='B', phone='03002220001', email='bob@example.com', clinic_id=c2.id)
        db.session.add_all([o1, o_other, o2])
        db.session.flush()

        pm = PaymentMethod(name='Cash', is_active=True)
        db.session.add(pm)
        db.session.flush()

        inv1 = Invoice(clinic_id=c1.id, invoice_number='INV-A-1', owner_id=o1.id, status='Draft')
        inv_other = Invoice(clinic_id=c1.id, invoice_number='INV-A-2', owner_id=o_other.id, status='Draft')
        inv2 = Invoice(
            clinic_id=c2.id,
            invoice_number='INV-B-1',
            owner_id=o2.id,
            subtotal=Decimal('999.00'),
            total_amount=Decimal('999.00'),
            paid_amount=Decimal('999.00'),
            status='Paid',
        )
        db.session.add_all([inv1, inv_other, inv2])
        db.session.commit()
        ids = {
            'staff1': staff1.id,
            'user_a': user_a.id,
            'inv1': inv1.id,
            'inv_other': inv_other.id,
            'pm': pm.id,
        }

    # Bug 1 & 6: Staff 1 sees only Clinic A totals (not 999.00 from Clinic B)
    with app.app_context():
        _login_as(client, db.session.get(User, ids['staff1']))
    idx_html = client.get('/billing/').get_data(as_text=True)
    assert '999.00' not in idx_html

    # Bug 3 & 4: Line discount respected, and tax recomputes when adding items
    client.post(f"/billing/invoices/{ids['inv1']}/items/add", data={
        'description': 'Consult',
        'item_type': 'Consultation',
        'quantity': '1',
        'unit_price': '1000.00',
        'discount': '100.00',
    })
    with app.app_context():
        inv = db.session.get(Invoice, ids['inv1'])
        assert inv.subtotal == Decimal('900.00')
        assert inv.tax_amount == Decimal('90.00')  # 10% of 900
        assert inv.total_amount == Decimal('990.00')

    # Add second item -> tax must recompute from 90.00 to 190.00 (not stay stale at 90.00)
    client.post(f"/billing/invoices/{ids['inv1']}/items/add", data={
        'description': 'X-Ray',
        'item_type': 'Laboratory',
        'quantity': '1',
        'unit_price': '1000.00',
        'discount': '0',
    })
    with app.app_context():
        inv = db.session.get(Invoice, ids['inv1'])
        assert inv.subtotal == Decimal('1900.00')
        assert inv.tax_amount == Decimal('190.00')
        assert inv.total_amount == Decimal('2090.00')

    # Bug 2: Overpayment and <= 0 payment rejected
    client.post(f"/billing/invoices/{ids['inv1']}/payments/new", data={
        'payment_method_id': str(ids['pm']),
        'amount': '3000.00',
    })
    client.post(f"/billing/invoices/{ids['inv1']}/payments/new", data={
        'payment_method_id': str(ids['pm']),
        'amount': '0',
    })
    with app.app_context():
        assert Payment.query.filter_by(invoice_id=ids['inv1']).count() == 0

    # Valid partial payment
    client.post(f"/billing/invoices/{ids['inv1']}/payments/new", data={
        'payment_method_id': str(ids['pm']),
        'amount': '500.00',
    })
    with app.app_context():
        inv = db.session.get(Invoice, ids['inv1'])
        assert inv.paid_amount == Decimal('500.00')

    # Bug 5: Paid/Partially-Paid invoice cannot be soft-deleted
    client.post(f"/billing/invoices/{ids['inv1']}/delete")
    with app.app_context():
        inv = db.session.get(Invoice, ids['inv1'])
        assert inv.deleted_at is None

    # Bug 6: User role cannot view other owner's invoice or totals
    with app.app_context():
        _login_as(client, db.session.get(User, ids['user_a']))
    assert client.get(f"/billing/invoices/{ids['inv_other']}").status_code == 403
    assert client.get(f"/billing/invoices/{ids['inv1']}").status_code == 200
    b_html = client.get('/billing/').get_data(as_text=True)
    assert 'INV-A-1' in b_html
    assert 'INV-A-2' not in b_html


def test_phase2_charge_capture_idempotency_snapshot_and_cancel(app, client):
    from datetime import date, time
    from app.models import Appointment, AppointmentType, Charge, LabOrder, LabOrderItem, LabTest, Medicine, MedicineBatch
    from app.services.charges import create_charge_from_appointment

    with app.app_context():
        c = Clinic(name='Charge Clinic', currency='PKR', tax_rate=Decimal('0.00'), is_active=True)
        sp = Species(name='Canine')
        apt_type = AppointmentType(name='General Consult', duration_minutes=30, base_fee=Decimal('1500.00'))
        db.session.add_all([c, sp, apt_type])
        db.session.flush()

        doc = _make_user(c.id, 'doc_chg', 'Doctor')
        owner = Owner(first_name='Sara', last_name='Khan', phone='03005551111', clinic_id=c.id)
        db.session.add(owner)
        db.session.flush()
        pet = Pet(name='Rocky', owner_id=owner.id, species_id=sp.id)
        db.session.add(pet)
        db.session.flush()

        apt = Appointment(
            clinic_id=c.id,
            pet_id=pet.id,
            doctor_id=doc.id,
            appointment_type_id=apt_type.id,
            appointment_date=date.today(),
            appointment_time=time(10, 0),
            status='Scheduled',
        )
        med = Medicine(name='Amox', base_price=Decimal('100.00'), clinic_id=c.id)
        lab_test = LabTest(name='CBC', code='CBC-CHG', category='Hematology', base_price=Decimal('850.00'))
        db.session.add_all([apt, med, lab_test])
        db.session.flush()

        batch = MedicineBatch(
            medicine_id=med.id,
            batch_number='B-1',
            quantity_received=20,
            quantity_remaining=20,
            selling_price=Decimal('120.00'),
            expiry_date=date(2028, 1, 1),
        )
        db.session.add(batch)
        db.session.commit()
        ids = {
            'doc': doc.id,
            'owner': owner.id,
            'pet': pet.id,
            'apt': apt.id,
            'apt_type': apt_type.id,
            'med': med.id,
            'batch': batch.id,
            'lab_test': lab_test.id,
        }

    with app.app_context():
        _login_as(client, db.session.get(User, ids['doc']))

    # 1. Completing appointment captures consultation fee; calling again is idempotent
    client.post(f"/appointments/{ids['apt']}/status", data={'new_status': 'Completed'})
    with app.app_context():
        apt = db.session.get(Appointment, ids['apt'])
        ch2 = create_charge_from_appointment(apt, created_by=ids['doc'])
        assert Charge.query.filter_by(reference_type='Appointment', reference_id=ids['apt']).count() == 1
        assert ch2.unit_price == Decimal('1500.00')

        # Price snapshot: changing AppointmentType.base_fee does NOT change captured charge
        at = db.session.get(AppointmentType, ids['apt_type'])
        at.base_fee = Decimal('2500.00')
        db.session.commit()
        assert db.session.get(Charge, ch2.id).unit_price == Decimal('1500.00')

    # 2. Cancelling appointment cancels pending charge
    client.post(f"/appointments/{ids['apt']}/cancel")
    with app.app_context():
        ch = Charge.query.filter_by(reference_type='Appointment', reference_id=ids['apt']).first()
        assert ch.status == 'Cancelled'

    # 3. Pharmacy dispense captures batch selling_price in same transaction
    client.post(f"/pharmacy/{ids['med']}/dispense", data={
        'batch_id': str(ids['batch']),
        'pet_id': str(ids['pet']),
        'quantity': '3',
    })
    with app.app_context():
        med_ch = Charge.query.filter_by(reference_type='StockMovement').first()
        assert med_ch is not None
        assert med_ch.quantity == 3
        assert med_ch.unit_price == Decimal('120.00')
        assert med_ch.owner_id == ids['owner']

    # 4. Lab order captures lab test base_price
    client.post('/lab/orders/new', data={
        'pet_id': str(ids['pet']),
        'doctor_id': str(ids['doc']),
        'test_mode': 'predefined',
        'lab_test_id': str(ids['lab_test']),
        'priority': 'Routine',
    })
    with app.app_context():
        lab_ch = Charge.query.filter_by(reference_type='LabOrderItem').first()
        assert lab_ch is not None
        assert lab_ch.unit_price == Decimal('850.00')

    # 5. GET /billing/charges lists pending charges
    res_chg = client.get(f"/billing/charges?owner_id={ids['owner']}")
    assert res_chg.status_code == 200
    assert b'Amox' in res_chg.data
    assert b'CBC' in res_chg.data


def test_phase3_checkout_atomic_and_double_submit_safe(app, client):
    from datetime import date, time
    from app.models import Appointment, AppointmentType, Charge
    from app.services.charges import create_charge_from_appointment

    with app.app_context():
        c = Clinic(name='CO Clinic', currency='PKR', tax_rate=Decimal('10.00'), is_active=True)
        sp = Species(name='Cat')
        apt_type = AppointmentType(name='Consult', duration_minutes=30, base_fee=Decimal('1000.00'))
        pm = PaymentMethod(name='Cash', clinic_id=c.id, is_active=True)
        db.session.add_all([c, sp, apt_type, pm])
        db.session.flush()

        staff = _make_user(c.id, 'staff_co', 'Receptionist')
        owner = Owner(first_name='Tariq', last_name='Ali', phone='03004445555', clinic_id=c.id)
        db.session.add(owner)
        db.session.flush()
        pet = Pet(name='Mimi', owner_id=owner.id, species_id=sp.id)
        db.session.add(pet)
        db.session.flush()

        apt = Appointment(
            clinic_id=c.id,
            pet_id=pet.id,
            doctor_id=staff.id,
            appointment_type_id=apt_type.id,
            appointment_date=date.today(),
            appointment_time=time(12, 0),
            status='Completed',
        )
        db.session.add(apt)
        db.session.flush()
        ch = create_charge_from_appointment(apt, created_by=staff.id)
        db.session.commit()
        ids = {'staff': staff.id, 'apt': apt.id, 'ch': ch.id, 'pm': pm.id}

    with app.app_context():
        _login_as(client, db.session.get(User, ids['staff']))

    # Appointment page shows Checkout button
    apt_html = client.get(f"/appointments/{ids['apt']}").get_data(as_text=True)
    assert f"/billing/checkout/{ids['apt']}" in apt_html

    # Checkout with collect_now=1
    r1 = client.post(f"/billing/checkout/{ids['apt']}", data={
        'charge_ids': [str(ids['ch'])],
        f"qty_{ids['ch']}": '1',
        f"disc_{ids['ch']}": '0.00',
        'invoice_discount': '0.00',
        'collect_now': '1',
        'payment_method_id': str(ids['pm']),
        'payment_amount': '1100.00',
    }, follow_redirects=False)
    assert r1.status_code == 302

    with app.app_context():
        ch_obj = db.session.get(Charge, ids['ch'])
        assert ch_obj.status == 'Billed'
        assert ch_obj.invoice_item_id is not None
        assert Invoice.query.filter_by(appointment_id=ids['apt']).count() == 1
        inv = Invoice.query.filter_by(appointment_id=ids['apt']).first()
        assert inv.total_amount == Decimal('1100.00')
        assert inv.paid_amount == Decimal('1100.00')

    # Double submit must NOT create a second invoice
    r2 = client.post(f"/billing/checkout/{ids['apt']}", data={
        'charge_ids': [str(ids['ch'])],
    }, follow_redirects=False)
    assert r2.status_code == 302
    with app.app_context():
        assert Invoice.query.filter_by(appointment_id=ids['apt']).count() == 1


def test_phase4_invoice_lifecycle_lock_void_and_credit_note(app, client):
    from app.models import Charge

    with app.app_context():
        c = Clinic(name='LC Clinic', currency='PKR', tax_rate=Decimal('0.00'), is_active=True)
        sp = Species(name='Cat')
        db.session.add_all([c, sp])
        db.session.flush()

        admin = _make_user(c.id, 'admin_lc', 'Admin')
        staff = _make_user(c.id, 'staff_lc', 'Receptionist')
        owner = Owner(first_name='Omar', last_name='Z', phone='03007778888', clinic_id=c.id)
        db.session.add(owner)
        db.session.flush()
        pet = Pet(name='Paws', owner_id=owner.id, species_id=sp.id)
        pm = PaymentMethod(name='Cash', clinic_id=c.id, is_active=True)
        db.session.add_all([pet, pm])
        db.session.flush()

        inv = Invoice(clinic_id=c.id, invoice_number='INV-LC-1', owner_id=owner.id, pet_id=pet.id, status='Draft')
        db.session.add(inv)
        db.session.flush()
        item = InvoiceItem(invoice_id=inv.id, description='Consult', item_type='Consultation', quantity=1, unit_price=Decimal('500.00'), total_price=Decimal('500.00'))
        db.session.add(item)
        db.session.flush()
        ch = Charge(
            clinic_id=c.id, owner_id=owner.id, pet_id=pet.id,
            description='Consult', item_type='Consultation', quantity=1, unit_price=Decimal('500.00'),
            reference_type='ManualTest', reference_id=1, status='Billed', invoice_item_id=item.id,
        )
        db.session.add(ch)
        recalculate_invoice(inv)
        db.session.commit()
        ids = {'admin': admin.id, 'staff': staff.id, 'inv': inv.id, 'item': item.id, 'ch': ch.id, 'pm': pm.id}

    # Draft stays Draft after recalculate_invoice
    with app.app_context():
        assert db.session.get(Invoice, ids['inv']).status == 'Draft'

    # Staff issues invoice -> becomes Issued & locked
    with app.app_context():
        _login_as(client, db.session.get(User, ids['staff']))
    client.post(f"/billing/invoices/{ids['inv']}/issue")
    with app.app_context():
        assert db.session.get(Invoice, ids['inv']).status == 'Issued'

    # Locked invoice rejects add_item and delete_item (400)
    assert client.post(f"/billing/invoices/{ids['inv']}/items/add", data={
        'description': 'Extra', 'item_type': 'Other', 'quantity': '1', 'unit_price': '100',
    }).status_code == 400
    assert client.post(f"/billing/invoices/{ids['inv']}/items/{ids['item']}/delete").status_code == 400

    # Staff cannot void (403)
    assert client.post(f"/billing/invoices/{ids['inv']}/void", data={'void_reason': 'Test'}).status_code == 403

    # Admin void without reason rejected (400); with reason + release_charges=1 succeeds
    with app.app_context():
        _login_as(client, db.session.get(User, ids['admin']))
    assert client.post(f"/billing/invoices/{ids['inv']}/void", data={'void_reason': ''}).status_code == 400
    r_void = client.post(f"/billing/invoices/{ids['inv']}/void", data={
        'void_reason': 'Entered by mistake',
        'release_charges': '1',
    })
    assert r_void.status_code == 302
    with app.app_context():
        assert db.session.get(Invoice, ids['inv']).status == 'Void'
        assert db.session.get(Charge, ids['ch']).status == 'Pending'

    # Credit note on a paid invoice
    with app.app_context():
        inv2 = Invoice(clinic_id=db.session.get(Invoice, ids['inv']).clinic_id, invoice_number='INV-LC-2', owner_id=db.session.get(Invoice, ids['inv']).owner_id, status='Issued', total_amount=Decimal('800.00'), paid_amount=Decimal('800.00'))
        db.session.add(inv2)
        db.session.commit()
        inv2_id = inv2.id
    r_cn = client.post(f"/billing/invoices/{inv2_id}/credit-note", data={
        'credit_amount': '200.00',
        'credit_reason': 'Overcharge adjustment',
    })
    assert r_cn.status_code == 302
    with app.app_context():
        cn = Invoice.query.filter_by(parent_invoice_id=inv2_id, invoice_type='CreditNote').first()
        assert cn is not None
        assert cn.total_amount == Decimal('-200.00')


def test_phase5_billable_item_lookup(app, client):
    from app.models import ClinicService, LabTest, Medicine

    with app.app_context():
        c1 = Clinic(name='Svc A', is_active=True)
        c2 = Clinic(name='Svc B', is_active=True)
        db.session.add_all([c1, c2])
        db.session.flush()
        staff = _make_user(c1.id, 'staff_svc', 'Receptionist')
        s1 = ClinicService(clinic_id=c1.id, name='Nail Trim', category='Grooming', price=Decimal('350.00'), is_active=True)
        s2 = ClinicService(clinic_id=c2.id, name='Other Trim', category='Grooming', price=Decimal('999.00'), is_active=True)
        m1 = Medicine(clinic_id=c1.id, name='Cefixime', base_price=Decimal('180.00'))
        l1 = LabTest(name='Urinalysis', code='UA-5', category='Urinalysis', base_price=Decimal('600.00'))
        db.session.add_all([s1, s2, m1, l1])
        db.session.commit()
        staff_id = staff.id

    with app.app_context():
        _login_as(client, db.session.get(User, staff_id))

    res = client.get('/lookup/billable_item').get_json()['results']
    names = [r['text'] for r in res]
    assert 'Nail Trim' in names
    assert 'Cefixime' in names
    assert 'Urinalysis' in names
    assert 'Other Trim' not in names


def test_phase6_overpayment_credit_auto_apply_refund_and_receipt(app, client):
    from app.models import OwnerCredit
    from app.utils.finance import get_owner_credit_balance

    with app.app_context():
        c = Clinic(name='Credit Clinic', currency='PKR', tax_rate=Decimal('0.00'), is_active=True)
        sp = Species(name='Cat')
        db.session.add_all([c, sp])
        db.session.flush()
        admin = _make_user(c.id, 'admin_cr', 'Admin')
        staff = _make_user(c.id, 'staff_cr', 'Receptionist')
        owner = Owner(first_name='Nadia', last_name='R', phone='03006667777', clinic_id=c.id)
        db.session.add(owner)
        db.session.flush()
        pet = Pet(name='Coco', owner_id=owner.id, species_id=sp.id)
        pm = PaymentMethod(name='Cash', clinic_id=c.id, is_active=True)
        db.session.add_all([pet, pm])
        db.session.flush()

        inv1 = Invoice(clinic_id=c.id, invoice_number='INV-CR-1', owner_id=owner.id, pet_id=pet.id, status='Issued')
        db.session.add(inv1)
        db.session.flush()
        db.session.add(InvoiceItem(invoice_id=inv1.id, description='Check', item_type='Consultation', quantity=1, unit_price=Decimal('500.00'), total_price=Decimal('500.00')))
        recalculate_invoice(inv1)
        db.session.commit()
        ids = {'admin': admin.id, 'staff': staff.id, 'owner': owner.id, 'inv1': inv1.id, 'pm': pm.id}

    # Staff records 700 on a 500 invoice with record_overpayment_as_credit=1 -> 200 owner credit
    with app.app_context():
        _login_as(client, db.session.get(User, ids['staff']))
    client.post(f"/billing/invoices/{ids['inv1']}/payments/new", data={
        'payment_method_id': str(ids['pm']),
        'amount': '700.00',
        'record_overpayment_as_credit': '1',
    })
    with app.app_context():
        assert db.session.get(Invoice, ids['inv1']).paid_amount == Decimal('500.00')
        assert get_owner_credit_balance(ids['owner']) == Decimal('200.00')
        pay = Payment.query.filter_by(invoice_id=ids['inv1']).first()
        pay_id = pay.id

    # Printable payment receipt
    rcp = client.get(f"/billing/payments/{pay_id}/receipt")
    assert rcp.status_code == 200
    assert b'INV-CR-1' in rcp.data

    # Auto-apply owner credit on next checkout
    client.post(f"/billing/checkout/owner/{ids['owner']}", data={
        'extra_description': 'Follow-up',
        'extra_item_type': 'Consultation',
        'extra_quantity': '1',
        'extra_unit_price': '300.00',
    })
    with app.app_context():
        assert get_owner_credit_balance(ids['owner']) == Decimal('0.00')
        inv2 = Invoice.query.filter(Invoice.id != ids['inv1'], Invoice.owner_id == ids['owner']).first()
        assert inv2.paid_amount == Decimal('200.00')
        assert inv2.balance_due == Decimal('100.00')

    # Staff cannot refund (403); Admin can refund with negative Payment
    assert client.post(f"/billing/invoices/{ids['inv1']}/refund", data={
        'refund_amount': '100.00',
        'refund_reason': 'Test',
    }).status_code == 403

    with app.app_context():
        _login_as(client, db.session.get(User, ids['admin']))
    client.post(f"/billing/invoices/{ids['inv1']}/refund", data={
        'refund_amount': '100.00',
        'refund_reason': 'Partial refund',
    })
    with app.app_context():
        inv1_obj = db.session.get(Invoice, ids['inv1'])
        assert inv1_obj.paid_amount == Decimal('400.00')
        assert inv1_obj.status == 'Partially-Paid'


def test_phase7_reports_and_tenant_isolation(app, client):
    from datetime import date, datetime, timezone

    with app.app_context():
        c1 = Clinic(name='Rep A', currency='PKR', is_active=True)
        c2 = Clinic(name='Rep B', currency='PKR', is_active=True)
        db.session.add_all([c1, c2])
        db.session.flush()
        staff1 = _make_user(c1.id, 'staff_rep1', 'Receptionist')
        user1 = _make_user(c1.id, 'client_rep1', 'User')
        o1 = Owner(first_name='A1', last_name='Test', phone='03001119901', clinic_id=c1.id)
        o2 = Owner(first_name='B2', last_name='Secret', phone='03001119902', clinic_id=c2.id)
        db.session.add_all([o1, o2])
        db.session.flush()
        pm = PaymentMethod(name='Card', clinic_id=c1.id, is_active=True)
        db.session.add(pm)
        db.session.flush()

        inv1 = Invoice(clinic_id=c1.id, invoice_number='INV-R-1', owner_id=o1.id, doctor_id=staff1.id, status='Issued', total_amount=Decimal('450.00'), paid_amount=Decimal('450.00'))
        inv2 = Invoice(clinic_id=c2.id, invoice_number='INV-R-2', owner_id=o2.id, status='Issued', total_amount=Decimal('888.00'), paid_amount=Decimal('888.00'))
        db.session.add_all([inv1, inv2])
        db.session.flush()
        db.session.add(InvoiceItem(invoice_id=inv1.id, description='Lab', item_type='Laboratory', quantity=1, unit_price=Decimal('450.00'), total_price=Decimal('450.00')))
        db.session.add(Payment(invoice_id=inv1.id, payment_method_id=pm.id, amount=Decimal('450.00'), status='Completed', received_by=staff1.id, payment_date=datetime.now(timezone.utc)))
        db.session.add(Payment(invoice_id=inv2.id, payment_method_id=pm.id, amount=Decimal('888.00'), status='Completed', payment_date=datetime.now(timezone.utc)))
        db.session.commit()
        ids = {'staff1': staff1.id, 'user1': user1.id}

    # Client role blocked from staff reports
    with app.app_context():
        _login_as(client, db.session.get(User, ids['user1']))
    assert client.get('/billing/reports/daily-closing').status_code == 403
    assert client.get('/billing/reports/aging').status_code == 403
    assert client.get('/billing/reports/revenue').status_code == 403

    # Staff sees only Clinic A data
    with app.app_context():
        _login_as(client, db.session.get(User, ids['staff1']))
    today_str = datetime.now(timezone.utc).date().isoformat()
    dc = client.get(f'/billing/reports/daily-closing?date={today_str}').get_data(as_text=True)
    assert '450.00' in dc
    assert '888.00' not in dc
    assert client.get('/billing/reports/aging').status_code == 200
    rev = client.get(f'/billing/reports/revenue?start={today_str}&end={today_str}').get_data(as_text=True)
    assert 'Laboratory' in rev
    assert '888.00' not in rev
    assert client.get(f'/billing/reports/daily-closing?date={today_str}&export=csv').status_code == 200
