"""Admin dashboard Team Status view: active/inactive for every role group."""
from datetime import date, time, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models import (
    Appointment,
    AppointmentType,
    Clinic,
    DoctorLeave,
    DoctorSchedule,
    Owner,
    Pet,
    Role,
    Species,
    User,
    UserRole,
)


def _user(clinic, role_name, email, username, first, last, is_active=True):
    role = Role.query.filter_by(name=role_name).first()
    if not role:
        role = Role(name=role_name)
        db.session.add(role)
        db.session.flush()
    user = User(
        clinic_id=clinic.id, email=email, username=username,
        first_name=first, last_name=last, is_active=is_active,
    )
    user.set_password('Pass1234!')
    db.session.add(user)
    db.session.flush()
    db.session.add(UserRole(user_id=user.id, role_id=role.id))
    return user


@pytest.fixture
def team_seed(app):
    ids = {}
    with app.app_context():
        clinic = Clinic(
            name='GreenPaws Veterinary Clinic', phone='+92 51 111 222 333',
            email='hello@greenpaws.test', address='123 Park Road',
            city='Islamabad', currency='PKR', is_active=True,
        )
        other_clinic = Clinic(
            name='Other Clinic', phone='+92 42 111 222 333',
            email='hello@other.test', address='1 Mall Road',
            city='Lahore', currency='PKR', is_active=True,
        )
        db.session.add_all([clinic, other_clinic])
        db.session.flush()

        admin = _user(clinic, 'Admin', 'admin@test.com', 'admin1', 'Hamza', 'Abubaker')
        doctor = _user(clinic, 'Doctor', 'ayesha@test.com', 'ayesha', 'Dr. Ayesha', 'Khan')
        leave_doctor = _user(clinic, 'Doctor', 'bilal@test.com', 'bilal', 'Bilal', 'Ahmed')
        inactive_doctor = _user(
            clinic, 'Doctor', 'old@test.com', 'olddoc', 'Old', 'Doctor',
            is_active=False,
        )
        nurse = _user(clinic, 'Nurse', 'sana@test.com', 'sana', 'Sana', 'Iqbal')
        pharmacist = _user(
            clinic, 'Pharmacist', 'pharm@test.com', 'pharm', 'Pharm', 'Inactive',
            is_active=False,
        )
        receptionist = _user(
            clinic, 'Receptionist', 'ali@test.com', 'ali', 'Ali', 'Raza',
            is_active=False,
        )
        staff = _user(clinic, 'Staff', 'usman@test.com', 'usman', 'Usman', 'Tariq')
        owner_user = _user(clinic, 'User', 'fatima@test.com', 'fatima', 'Fatima', 'Noor')
        outsider = _user(
            other_clinic, 'Doctor', 'outsider@test.com', 'outsider',
            'Outsider', 'Doctor', is_active=False,
        )

        today = date.today()
        db.session.add(DoctorSchedule(
            doctor_id=doctor.id, clinic_id=clinic.id,
            day_of_week=today.weekday(),
            start_time=time(9, 0), end_time=time(17, 0), is_available=True,
        ))
        db.session.add(DoctorLeave(
            doctor_id=leave_doctor.id, clinic_id=clinic.id,
            start_date=today, end_date=today + timedelta(days=1),
            reason='Family leave',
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
        db.session.add(Appointment(
            pet_id=pet.id, doctor_id=doctor.id, clinic_id=clinic.id,
            appointment_type_id=appt_type.id, appointment_date=today,
            appointment_time=time(10, 0), status='In-Consultation',
        ))

        db.session.commit()
        ids = {
            'clinic_id': clinic.id,
            'admin': admin.id,
            'doctor': doctor.id,
            'nurse': nurse.id,
            'staff': staff.id,
            'owner_user': owner_user.id,
            'inactive_doctor': inactive_doctor.id,
            'pharmacist': pharmacist.id,
            'outsider': outsider.id,
        }
    return ids


def _login(app, user_id):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user_id)
        sess['_fresh'] = True
    return client


def test_admin_sees_team_status_all_groups(app, team_seed):
    client = _login(app, team_seed['admin'])
    res = client.get('/dashboard')
    assert res.status_code == 200
    html = res.get_data(as_text=True)

    assert 'Team status' in html
    # Summary counts per group.
    assert 'Doctors: 2 active · 1 inactive' in html
    assert 'Nurse &amp; Pharmacist: 1 active · 1 inactive' in html
    assert 'Staff &amp; Reception: 1 active · 1 inactive' in html
    assert 'Admin &amp; Others: 1 active · 0 inactive' in html
    assert '5 active · 3 inactive · 8 total' in html

    # Everyone visible, inactive clearly marked; Dr. prefix deduped.
    assert 'Dr. Ayesha Khan' in html
    assert 'Dr. Dr.' not in html
    assert 'Dr. Old Doctor' in html
    assert 'Account deactivated' in html
    assert html.count('data-status="inactive"') == 3
    assert html.count('data-status="active"') == 5
    assert 'data-group="doctors"' in html
    assert 'data-group="clinical"' in html
    assert 'data-group="staff"' in html
    assert 'data-group="admin"' in html

    # Real status detail from existing data.
    assert 'Today 9:00 AM–5:00 PM' in html
    assert 'In consultation now' in html
    assert 'On leave today' in html

    # Filters + manage links.
    assert 'data-team-role="all"' in html
    assert 'data-team-role="doctors"' in html
    assert 'data-team-status="active"' in html
    assert 'data-team-status="inactive"' in html
    assert '/admin/staff' in html

    # Pet-owner account is not a team member; other clinic never leaks.
    team_section = html.split('id="teamStatus"')[1].split("Today's appointment queue")[0]
    assert 'Fatima Noor' not in team_section
    assert 'Outsider' not in html


@pytest.mark.parametrize('key', ['doctor', 'nurse', 'staff', 'owner_user'])
def test_non_admin_dashboards_have_no_team_status(app, team_seed, key):
    client = _login(app, team_seed[key])
    res = client.get('/dashboard')
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert 'id="teamStatus"' not in html
    assert 'Dr. Old Doctor' not in html


def test_inactive_doctor_not_on_public_clinic_page(app, team_seed):
    client = app.test_client()
    res = client.get('/clinics/greenpaws-veterinary-clinic')
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert 'Old Doctor' not in html
    assert 'Ayesha Khan' in html
