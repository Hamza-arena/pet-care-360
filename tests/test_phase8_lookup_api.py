from datetime import UTC, datetime, timedelta

from app.extensions import db
from app.models import Clinic, Medicine, Owner, Pet, Role, Species, User, UserRole


def _login_as(client, user):
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user.id)
        sess['_fresh'] = True


def _create_clinic_user(clinic_id, username, email, role_name='Staff'):
    role = Role.query.filter_by(name=role_name).first()
    if not role:
        role = Role(name=role_name, description=role_name)
        db.session.add(role)
        db.session.flush()
    user = User(
        username=username,
        email=email,
        first_name=username,
        last_name='User',
        clinic_id=clinic_id,
        is_active=True,
    )
    user.set_password('Secret@123')
    db.session.add(user)
    db.session.flush()
    db.session.add(UserRole(user_id=user.id, role_id=role.id))
    return user


def test_lookup_requires_login(client):
    resp = client.get('/lookup/pet')
    assert resp.status_code in (302, 401)


def test_lookup_tenant_isolation_and_soft_delete(app, client):
    with app.app_context():
        c1 = Clinic(name='Clinic A', is_active=True)
        c2 = Clinic(name='Clinic B', is_active=True)
        sp = Species(name='Cat')
        db.session.add_all([c1, c2, sp])
        db.session.flush()

        u1 = _create_clinic_user(c1.id, 'staff_a', 'staff_a@example.com')
        o1 = Owner(first_name='Ali', last_name='Khan', phone='03001112222', clinic_id=c1.id)
        o2 = Owner(first_name='Sara', last_name='Malik', phone='03009998888', clinic_id=c2.id)
        db.session.add_all([o1, o2])
        db.session.flush()

        p1 = Pet(name='Bella', owner_id=o1.id, species_id=sp.id, microchip_number='MC-100')
        p_del = Pet(
            name='DeletedPet',
            owner_id=o1.id,
            species_id=sp.id,
            deleted_at=datetime.now(UTC),
        )
        p2 = Pet(name='Max', owner_id=o2.id, species_id=sp.id, microchip_number='MC-200')
        m1 = Medicine(name='Amoxicillin', generic_name='Amox', strength='250mg', base_price=150, clinic_id=c1.id)
        m2 = Medicine(name='Ketamine', generic_name='Ket', strength='50mg', base_price=500, clinic_id=c2.id)
        db.session.add_all([p1, p_del, p2, m1, m2])
        db.session.commit()
        u1_id, p1_id, o1_id, m1_id = u1.id, p1.id, o1.id, m1.id

    with app.app_context():
        user = db.session.get(User, u1_id)
        _login_as(client, user)

    # Pet lookup: only Clinic A active pet, formatted text/sub, searchable by owner phone
    resp = client.get('/lookup/pet?q=03001112222')
    assert resp.status_code == 200
    data = resp.get_json()
    assert len(data['results']) == 1
    assert data['results'][0]['id'] == p1_id
    assert data['results'][0]['text'] == 'Bella (Cat)'
    assert 'Owner: Ali Khan - 03001112222' in data['results'][0]['sub']
    assert data['has_more'] is False

    # Clinic B pet never visible
    resp_b = client.get('/lookup/pet?q=Max')
    assert resp_b.get_json()['results'] == []

    # Soft-deleted pet hidden
    resp_del = client.get('/lookup/pet?q=DeletedPet')
    assert resp_del.get_json()['results'] == []

    # Medicine tenant isolation
    resp_med = client.get('/lookup/medicine')
    med_ids = [r['id'] for r in resp_med.get_json()['results']]
    assert med_ids == [m1_id]

    # ?ids= hydration respects tenant
    resp_ids = client.get(f'/lookup/owner?ids={o1_id},99999')
    assert [r['id'] for r in resp_ids.get_json()['results']] == [o1_id]


def test_lookup_pagination_and_prefix_ranking(app, auth_client):
    with app.app_context():
        c = Clinic(name='Main Clinic', is_active=True)
        db.session.add(c)
        db.session.flush()
        for i in range(25):
            name = f'Owner{i:02d}' if i != 5 else 'Zebra'
            db.session.add(Owner(first_name=name, last_name='Test', phone=f'0300000{i:04d}', clinic_id=c.id))
        db.session.add(Owner(first_name='AlphaZebra', last_name='Test', phone='03111111111', clinic_id=c.id))
        db.session.commit()

    p1 = auth_client.get('/lookup/owner?page=1').get_json()
    assert len(p1['results']) == 20
    assert p1['has_more'] is True

    p2 = auth_client.get('/lookup/owner?page=2').get_json()
    assert len(p2['results']) == 6
    assert p2['has_more'] is False

    # Prefix match ("Zebra") ranked ahead of substring match ("AlphaZebra")
    ranked = auth_client.get('/lookup/owner?q=Zeb').get_json()['results']
    assert ranked[0]['text'].startswith('Zebra')
    assert ranked[1]['text'].startswith('AlphaZebra')


def test_lookup_select_field_and_tenant_resolution(app, client):
    from app.forms.fields import LookupSelectField, resolve_tenant_record
    from flask_wtf import FlaskForm
    from wtforms.validators import DataRequired

    class DummyForm(FlaskForm):
        pet_id = LookupSelectField('Pet', validators=[DataRequired()])

    with app.app_context():
        c1 = Clinic(name='Clinic One', is_active=True)
        c2 = Clinic(name='Clinic Two', is_active=True)
        sp = Species(name='Dog')
        db.session.add_all([c1, c2, sp])
        db.session.flush()

        u1 = _create_clinic_user(c1.id, 'doc_one', 'doc_one@example.com', 'Doctor')
        o1 = Owner(first_name='Own', last_name='One', phone='03001110001', clinic_id=c1.id)
        o2 = Owner(first_name='Own', last_name='Two', phone='03001110002', clinic_id=c2.id)
        db.session.add_all([o1, o2])
        db.session.flush()

        p1 = Pet(name='Rex', owner_id=o1.id, species_id=sp.id)
        p2 = Pet(name='ForeignDog', owner_id=o2.id, species_id=sp.id)
        db.session.add_all([p1, p2])
        db.session.commit()
        u1_id, p1_id, p2_id = u1.id, p1.id, p2.id

    with app.app_context():
        user = db.session.get(User, u1_id)
        _login_as(client, user)

    # Verify LookupSelectField accepts posted ID without preloaded choices,
    # and resolve_tenant_record rejects foreign-tenant IDs
    with app.test_request_context('/', method='POST', data={'pet_id': str(p1_id)}):
        form = DummyForm()
        assert form.validate() is True
        assert form.pet_id.data == p1_id

    with app.test_request_context('/'):
        from flask_login import login_user
        with app.app_context():
            u = db.session.get(User, u1_id)
            login_user(u)
            assert resolve_tenant_record(Pet, p1_id) is not None
            assert resolve_tenant_record(Pet, p2_id) is None


def test_foreign_tenant_post_rejected_and_e2e_form_submits(app, client):
    from datetime import date, time
    from decimal import Decimal
    from app.models import (
        Appointment,
        AppointmentType,
        Invoice,
        LabOrder,
        LabTest,
        MedicalRecord,
        PrescriptionItem,
        VaccinationRecord,
        VaccineCatalog,
    )

    with app.app_context():
        c1 = Clinic(name='Clinic Alpha', is_active=True)
        c2 = Clinic(name='Clinic Beta', is_active=True)
        sp = Species(name='Canine')
        apt_type = AppointmentType(name='Consult', duration_minutes=30, base_fee=Decimal('1000.00'))
        lab_test = LabTest(name='CBC Panel', code='CBC-T', category='Hematology', base_price=Decimal('900.00'))
        vax = VaccineCatalog(name='Rabies-T', manufacturer='Zoetis', validity_months=12)
        db.session.add_all([c1, c2, sp, apt_type, lab_test, vax])
        db.session.flush()

        doc = _create_clinic_user(c1.id, 'doc_alpha', 'doc_alpha@example.com', 'Doctor')
        o1 = Owner(first_name='Ali', last_name='Raza', phone='03001234567', clinic_id=c1.id)
        o2 = Owner(first_name='Bilal', last_name='Foreign', phone='03007654321', clinic_id=c2.id)
        db.session.add_all([o1, o2])
        db.session.flush()

        p1 = Pet(name='Milo', owner_id=o1.id, species_id=sp.id)
        p2 = Pet(name='Ghost', owner_id=o2.id, species_id=sp.id)
        m1 = Medicine(name='Amoxil', strength='250mg', base_price=Decimal('200.00'), clinic_id=c1.id)
        m2 = Medicine(name='ForeignMed', strength='100mg', base_price=Decimal('300.00'), clinic_id=c2.id)
        db.session.add_all([p1, p2, m1, m2])
        db.session.flush()

        rec = MedicalRecord(
            clinic_id=c1.id,
            pet_id=p1.id,
            doctor_id=doc.id,
            visit_date=datetime.now(UTC),
            chief_complaint='Fever',
        )
        db.session.add(rec)
        db.session.commit()

        ids = {
            'doc': doc.id,
            'c1': c1.id,
            'o1': o1.id,
            'o2': o2.id,
            'p1': p1.id,
            'p2': p2.id,
            'm1': m1.id,
            'm2': m2.id,
            'apt_type': apt_type.id,
            'lab_test': lab_test.id,
            'vax': vax.id,
            'rec': rec.id,
        }

    with app.app_context():
        _login_as(client, db.session.get(User, ids['doc']))

    # 1. Foreign-tenant IDs must be rejected on POST
    r_apt_bad = client.post('/appointments/new', data={
        'pet_id': str(ids['p2']),
        'doctor_id': str(ids['doc']),
        'clinic_id': str(ids['c1']),
        'appointment_type_id': str(ids['apt_type']),
        'appointment_date': (date.today() + timedelta(days=1)).isoformat(),
        'appointment_time': '10:00',
        'reason': 'Checkup',
    })
    assert r_apt_bad.status_code == 403

    r_rx_bad = client.post(f"/medical/{ids['rec']}/prescriptions/add", data={
        'medicine_id': str(ids['m2']),
        'dosage': '1 tab',
        'frequency': 'BID',
        'quantity': '5',
    })
    assert r_rx_bad.status_code == 403

    r_inv_bad = client.post('/billing/invoices/new', data={
        'owner_id': str(ids['o2']),
    })
    assert r_inv_bad.status_code == 403

    # 2. End-to-end valid submits
    r_apt_ok = client.post('/appointments/new', data={
        'pet_id': str(ids['p1']),
        'doctor_id': str(ids['doc']),
        'clinic_id': str(ids['c1']),
        'appointment_type_id': str(ids['apt_type']),
        'appointment_date': (date.today() + timedelta(days=1)).isoformat(),
        'appointment_time': '11:00',
        'reason': 'Annual checkup',
    }, follow_redirects=False)
    assert r_apt_ok.status_code == 302

    r_rx_ok = client.post(f"/medical/{ids['rec']}/prescriptions/add", data={
        'medicine_id': str(ids['m1']),
        'dosage': '250mg',
        'frequency': 'BID',
        'duration': '5 days',
        'quantity': '10',
    }, follow_redirects=False)
    assert r_rx_ok.status_code == 302

    r_lab_ok = client.post('/lab/orders/new', data={
        'pet_id': str(ids['p1']),
        'doctor_id': str(ids['doc']),
        'test_mode': 'predefined',
        'lab_test_id': str(ids['lab_test']),
        'priority': 'Routine',
    }, follow_redirects=False)
    assert r_lab_ok.status_code == 302

    r_vax_ok = client.post('/vaccination/new', data={
        'pet_id': str(ids['p1']),
        'vaccine_id': str(ids['vax']),
        'doctor_id': str(ids['doc']),
        'administration_date': date.today().isoformat(),
        'dose_number': '1',
        'site_of_administration': 'Right Shoulder (SC)',
    }, follow_redirects=False)
    assert r_vax_ok.status_code == 302

    r_inv_ok = client.post('/billing/invoices/new', data={
        'owner_id': str(ids['o1']),
        'pet_id': str(ids['p1']),
    }, follow_redirects=False)
    assert r_inv_ok.status_code == 302

    with app.app_context():
        assert Appointment.query.filter_by(pet_id=ids['p1']).count() == 1
        assert Appointment.query.filter_by(pet_id=ids['p2']).count() == 0
        assert PrescriptionItem.query.filter_by(medicine_id=ids['m1']).count() == 1
        assert PrescriptionItem.query.filter_by(medicine_id=ids['m2']).count() == 0
        assert LabOrder.query.filter_by(pet_id=ids['p1']).count() == 1
        assert VaccinationRecord.query.filter_by(pet_id=ids['p1']).count() == 1
        assert Invoice.query.filter_by(owner_id=ids['o1']).count() == 1
        assert Invoice.query.filter_by(owner_id=ids['o2']).count() == 0


