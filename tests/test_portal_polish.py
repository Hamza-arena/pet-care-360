"""Doctor profile window + portal polish regressions (Phase 1 follow-up)."""
import re
from datetime import date, time, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models import (
    Appointment,
    AppointmentType,
    Clinic,
    DoctorSchedule,
    Invoice,
    Owner,
    Payment,
    Pet,
    QueueToken,
    Role,
    Species,
    StaffProfile,
    User,
    UserRole,
)
from app.utils.display import doctor_display_name, person_initials, strip_dr_prefix


def _user(clinic, role_name, email, username, first, last):
    role = Role.query.filter_by(name=role_name).first()
    if not role:
        role = Role(name=role_name)
        db.session.add(role)
        db.session.flush()
    user = User(
        clinic_id=clinic.id, email=email, username=username,
        first_name=first, last_name=last, is_active=True,
    )
    user.set_password('Pass1234!')
    db.session.add(user)
    db.session.flush()
    db.session.add(UserRole(user_id=user.id, role_id=role.id))
    return user


@pytest.fixture
def polish_seed(app):
    ids = {}
    with app.app_context():
        clinic = Clinic(
            name='GreenPaws Veterinary Clinic', phone='+92 51 111 222 333',
            email='hello@greenpaws.test', address='123 Park Road',
            city='Islamabad', currency='PKR', is_active=True,
        )
        db.session.add(clinic)
        db.session.flush()

        # Receptionist name sorts first alphabetically on purpose.
        receptionist = _user(clinic, 'Receptionist', 'ali@test.com', 'ali', 'Ali', 'Raza')
        nurse = _user(clinic, 'Nurse', 'sana@test.com', 'sana', 'Sana', 'Iqbal')
        doctor = _user(clinic, 'Doctor', 'ayesha@test.com', 'ayesha', 'Dr. Ayesha', 'Khan')
        admin = _user(clinic, 'Admin', 'admin@test.com', 'admin1', 'Hamza', 'Abubaker')
        owner_user = _user(clinic, 'User', 'fatima@test.com', 'fatima', 'Fatima', 'Noor')
        db.session.add(StaffProfile(
            user_id=doctor.id, qualification='DVM, MPhil',
            specialization='Small Animal Medicine', experience_years=8,
            bio='Preventive care focus.', consultation_fee=Decimal('2500'),
        ))
        for day in range(5):  # Mon-Fri
            db.session.add(DoctorSchedule(
                doctor_id=doctor.id, clinic_id=clinic.id, day_of_week=day,
                start_time=time(9, 0), end_time=time(17, 0), is_available=True,
            ))

        owner = Owner(
            clinic_id=clinic.id, first_name='Fatima', last_name='Noor',
            email='fatima@test.com', phone='03001234567',
        )
        db.session.add(owner)
        db.session.flush()
        species = Species(name='Dog')
        db.session.add(species)
        db.session.flush()
        pet = Pet(owner_id=owner.id, species_id=species.id, name='Bruno')
        db.session.add(pet)
        appt_type = AppointmentType(name='Consultation', base_fee=Decimal('2500'))
        db.session.add(appt_type)
        db.session.flush()

        today = date.today()
        for i, token_status in enumerate(['Waiting', 'Waiting', 'Serving']):
            appt = Appointment(
                pet_id=pet.id, doctor_id=doctor.id, clinic_id=clinic.id,
                appointment_type_id=appt_type.id, appointment_date=today,
                appointment_time=time(10 + i, 0), status='Scheduled',
            )
            db.session.add(appt)
            db.session.flush()
            db.session.add(QueueToken(
                clinic_id=clinic.id, appointment_id=appt.id, token_date=today,
                token_number=f'Q-{i + 1:03d}', status=token_status,
            ))

        invoice = Invoice(
            clinic_id=clinic.id, invoice_number='INV-1', owner_id=owner.id,
            total_amount=Decimal('5000'), paid_amount=Decimal('5000'),
            status='Paid',
        )
        db.session.add(invoice)
        db.session.flush()
        db.session.add(Payment(
            invoice_id=invoice.id, amount=Decimal('5000'), status='Completed',
        ))
        # Paid invoice with no payment recorded today must not inflate receipts.
        db.session.add(Invoice(
            clinic_id=clinic.id, invoice_number='INV-2', owner_id=owner.id,
            total_amount=Decimal('9000'), paid_amount=Decimal('9000'),
            status='Paid', issue_date=None,
        ))
        db.session.commit()
        ids = {
            'doctor': doctor.id, 'admin': admin.id, 'owner_user': owner_user.id,
            'receptionist': receptionist.id, 'nurse': nurse.id,
        }
    yield ids


def _login(app, user_id):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user_id)
        sess['_fresh'] = True
    return client


def test_display_helpers_dedupe_dr_prefix():
    assert strip_dr_prefix('Dr. Dr. Ayesha') == 'Ayesha'
    assert doctor_display_name('Dr. Ayesha') == 'Dr. Ayesha'
    assert doctor_display_name('Ayesha') == 'Dr. Ayesha'
    assert person_initials('Dr. Ayesha', 'Khan') == 'AK'


def test_doctor_profile_window_data_and_team_order(client, polish_seed):
    html = client.get('/clinics/greenpaws-veterinary-clinic').data.decode()
    # Doctors first, then clinical staff, receptionist last.
    assert html.index('Dr. Ayesha Khan') < html.index('Sana Iqbal') < html.index('Ali Raza')
    assert 'Dr. Dr.' not in html
    # Modal data wired from real model fields.
    assert 'data-initials="AK"' in html
    assert 'data-fee="PKR 2,500"' in html
    assert 'Mon–Fri 9:00 AM–5:00 PM' in html
    assert f"doctor_id={polish_seed['doctor']}" in html
    assert 'id="teamDetailAvatar"' in html
    assert 'id="teamDetailFeeRow"' in html


def test_booking_form_preselects_doctor(app, polish_seed):
    owner_client = _login(app, polish_seed['owner_user'])
    html = owner_client.get(
        f"/appointments/new?doctor_id={polish_seed['doctor']}"
    ).data.decode()
    assert (
        f'data-selected-id="{polish_seed["doctor"]}"' in html
        or re.search(rf'<option[^>]*selected[^>]*value="{polish_seed["doctor"]}"', html)
        or re.search(rf'<option[^>]*value="{polish_seed["doctor"]}"[^>]*selected', html)
    ), 'doctor should be pre-selected in the booking form'
    # Unknown doctor id is ignored, form still renders.
    assert owner_client.get('/appointments/new?doctor_id=99999').status_code == 200


def test_owner_my_pets_wording(app, polish_seed):
    owner_client = _login(app, polish_seed['owner_user'])
    html = owner_client.get('/pets/').data.decode()
    assert 'My Pets' in html
    assert 'View pet' in html
    assert 'Add pet' in html
    assert 'Dossier' not in html
    assert 'Register pet' not in html
    portal = owner_client.get('/dashboard').data.decode()
    assert 'Dossier' not in portal
    assert 'View pet' in portal


def test_doctor_greeting_and_queue_counts(app, polish_seed):
    doctor_client = _login(app, polish_seed['doctor'])
    html = doctor_client.get('/dashboard').data.decode()
    assert 'Welcome, Dr. Ayesha' in html
    assert 'Dr. Dr.' not in html
    assert 'Waiting now' in html
    assert "3 in queue today" in html


def test_staff_queue_counts(app, polish_seed):
    staff_client = _login(app, polish_seed['receptionist'])
    html = staff_client.get('/dashboard').data.decode()
    assert 'Waiting now' in html
    assert "3 in queue today" in html


def test_admin_payments_received_today(app, polish_seed):
    admin_client = _login(app, polish_seed['admin'])
    html = admin_client.get('/dashboard').data.decode()
    assert 'Payments received today' in html
    assert '5000.00' in html
    assert '14000' not in html
