import re
from datetime import date, time

import pytest

from app.extensions import db
from app.models import (
    Appointment,
    AppointmentType,
    AuditLog,
    Clinic,
    DoctorSchedule,
    Owner,
    Pet,
    Role,
    Species,
    StaffProfile,
    User,
    UserRole,
)


@pytest.fixture
def staff_env(app):
    with app.app_context():
        clinic = Clinic.query.first()
        if not clinic:
            clinic = Clinic(
                name='Staff Test Clinic',
                currency='PKR',
                subscription_plan='Professional',
                subscription_status='active',
                max_users=10,
                max_pets=500,
            )
            db.session.add(clinic)
        else:
            clinic.subscription_status = 'active'
            clinic.max_users = 10
        db.session.flush()

        other_clinic = Clinic(
            name='Other Clinic',
            currency='PKR',
            subscription_plan='Professional',
            subscription_status='active',
            max_users=10,
            max_pets=500,
        )
        db.session.add(other_clinic)
        db.session.flush()

        role_map = {}
        for rname in ['Admin', 'Doctor', 'Receptionist', 'Staff', 'User']:
            r = Role.query.filter_by(name=rname).first()
            if not r:
                r = Role(name=rname)
                db.session.add(r)
                db.session.flush()
            role_map[rname] = r

        def _mk_user(email, username, role_name, cid):
            u = User.query.filter_by(email=email).first()
            if not u:
                u = User(
                    clinic_id=cid,
                    email=email,
                    username=username,
                    first_name=role_name,
                    last_name='Tester',
                    phone='03001112233',
                    is_active=True,
                )
                u.set_password('Pass1234!')
                db.session.add(u)
                db.session.flush()
                db.session.add(UserRole(user_id=u.id, role_id=role_map[role_name].id))
            return u

        admin = _mk_user('p12_admin@test.com', 'p12_admin', 'Admin', clinic.id)
        doctor = _mk_user('p12_doc@test.com', 'p12_doc', 'Doctor', clinic.id)
        staff_u = _mk_user('p12_staff@test.com', 'p12_staff', 'Receptionist', clinic.id)
        owner_u = _mk_user('p12_user@test.com', 'p12_user', 'User', clinic.id)
        other_user = _mk_user('p12_other@test.com', 'p12_other', 'Doctor', other_clinic.id)

        db.session.commit()
        return {
            'clinic_id': clinic.id,
            'other_clinic_id': other_clinic.id,
            'admin_id': admin.id,
            'doctor_id': doctor.id,
            'staff_id': staff_u.id,
            'user_id': owner_u.id,
            'other_user_id': other_user.id,
            'role_ids': {k: v.id for k, v in role_map.items()},
        }


def _login(client, email, password='Pass1234!'):
    return client.post(
        '/auth/login',
        data={'email': email, 'password': password},
        follow_redirects=True,
    )


def test_rbac_blocks_non_admin_staff_routes(client, staff_env):
    doc_id = staff_env['doctor_id']
    for email in ['p12_doc@test.com', 'p12_staff@test.com', 'p12_user@test.com']:
        _login(client, email)
        assert client.get('/admin/staff/new').status_code == 403
        assert client.get(f'/admin/staff/{doc_id}/edit').status_code == 403
        assert client.post(f'/admin/staff/{doc_id}/deactivate').status_code == 403
        assert client.post(f'/admin/staff/{doc_id}/activate').status_code == 403
        assert client.post(f'/admin/staff/{doc_id}/reset-password').status_code == 403
        client.post('/auth/logout')


def test_create_doctor_e2e_and_temp_password_flow(client, app, staff_env):
    _login(client, 'p12_admin@test.com')

    # Never offer User role on staff form
    resp_get = client.get('/admin/staff/new')
    assert resp_get.status_code == 200
    assert f'value="{staff_env["role_ids"]["User"]}"'.encode() not in resp_get.data

    resp = client.post(
        '/admin/staff/new',
        data={
            'first_name': 'Ayesha',
            'last_name': 'Malik',
            'email': 'ayesha.vet@test.com',
            'username': 'ayesha_vet',
            'phone': '03009998877',
            'role_id': staff_env['role_ids']['Doctor'],
            'department': 'Surgery',
            'specialization': 'Feline Orthopedics',
            'qualification': 'DVM, MS',
            'experience_years': '7',
            'bio': 'Board-certified feline surgeon.',
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b'Temporary Credentials Ready' in resp.data

    m = re.search(rb'id="tempPasswordValue"[^>]*>([^<]+)<', resp.data)
    assert m is not None
    temp_pw = m.group(1).decode().strip()
    assert len(temp_pw) >= 12

    with app.app_context():
        created = User.query.filter_by(email='ayesha.vet@test.com').first()
        assert created is not None
        assert created.clinic_id == staff_env['clinic_id']
        assert created.has_role('Doctor')
        assert created.must_change_password is True
        assert created.staff_profile is not None
        assert created.staff_profile.employee_id.startswith(f"EMP-{staff_env['clinic_id']}-")
        assert created.staff_profile.specialization == 'Feline Orthopedics'
        assert created.staff_profile.qualification == 'DVM, MS'
        assert created.staff_profile.experience_years == 7

        audit = AuditLog.query.filter_by(entity_type='User', entity_id=created.id, action='CREATE').first()
        assert audit is not None
        assert temp_pw not in audit.details

    client.post('/auth/logout')

    # Doctor logs in with temp password -> forced to change_password
    resp_login = client.post(
        '/auth/login',
        data={'email': 'ayesha.vet@test.com', 'password': temp_pw},
        follow_redirects=False,
    )
    assert resp_login.status_code == 302
    assert '/auth/change-password' in resp_login.location

    # Trying to visit / is also redirected to /auth/change-password
    resp_dash = client.get('/', follow_redirects=False)
    assert resp_dash.status_code == 302
    assert '/auth/change-password' in resp_dash.location

    # Change password clears flag
    resp_chg = client.post(
        '/auth/change-password',
        data={
            'current_password': temp_pw,
            'new_password': 'NewStrongPass99!',
            'confirm_new_password': 'NewStrongPass99!',
        },
        follow_redirects=True,
    )
    assert resp_chg.status_code == 200
    with app.app_context():
        refreshed = User.query.filter_by(email='ayesha.vet@test.com').first()
        assert refreshed.must_change_password is False
    assert client.get('/').status_code == 200


def test_duplicate_email_username_and_plan_limit(client, app, staff_env):
    _login(client, 'p12_admin@test.com')

    resp_dup = client.post(
        '/admin/staff/new',
        data={
            'first_name': 'Dup',
            'last_name': 'User',
            'email': 'p12_doc@test.com',
            'username': 'p12_doc',
            'phone': '03001234567',
            'role_id': staff_env['role_ids']['Doctor'],
        },
        follow_redirects=True,
    )
    assert resp_dup.status_code == 200
    assert b'A user with this email already exists.' in resp_dup.data
    assert b'A user with this username already exists.' in resp_dup.data

    # Enforce plan limit
    with app.app_context():
        clinic = db.session.get(Clinic, staff_env['clinic_id'])
        clinic.max_users = 1
        db.session.commit()

    resp_limit = client.post(
        '/admin/staff/new',
        data={
            'first_name': 'Blocked',
            'last_name': 'User',
            'email': 'blocked.limit@test.com',
            'username': 'blocked_limit',
            'phone': '03001234567',
            'role_id': staff_env['role_ids']['Doctor'],
        },
        follow_redirects=True,
    )
    assert resp_limit.status_code == 200
    assert b'Plan limit reached' in resp_limit.data
    with app.app_context():
        assert User.query.filter_by(email='blocked.limit@test.com').first() is None
        clinic = db.session.get(Clinic, staff_env['clinic_id'])
        clinic.max_users = 10
        db.session.commit()


def test_deactivate_reset_guards_and_cross_clinic(client, app, staff_env):
    with app.app_context():
        clinic = db.session.get(Clinic, staff_env['clinic_id'])
        sp = Species.query.first() or Species(name='Canine')
        db.session.add(sp)
        db.session.flush()
        apt_type = AppointmentType.query.first() or AppointmentType(name='Consult', base_fee=500)
        db.session.add(apt_type)
        db.session.flush()
        owner = Owner(clinic_id=clinic.id, first_name='Ali', last_name='Raza', phone='03007654321')
        db.session.add(owner)
        db.session.flush()
        pet = Pet(owner_id=owner.id, species_id=sp.id, name='Rex', gender='Male')
        db.session.add(pet)
        db.session.flush()
        apt = Appointment(
            clinic_id=clinic.id,
            pet_id=pet.id,
            doctor_id=staff_env['doctor_id'],
            appointment_type_id=apt_type.id,
            appointment_date=date.today(),
            appointment_time=time(10, 0),
            status='Scheduled',
        )
        db.session.add(apt)
        db.session.commit()
        apt_id = apt.id

    _login(client, 'p12_admin@test.com')

    # Self-deactivation blocked
    client.post(f'/admin/staff/{staff_env["admin_id"]}/deactivate', follow_redirects=True)
    with app.app_context():
        assert db.session.get(User, staff_env['admin_id']).is_active is True

    # Self-demotion blocked
    client.post(
        f'/admin/staff/{staff_env["admin_id"]}/edit',
        data={
            'first_name': 'Admin',
            'last_name': 'Tester',
            'email': 'p12_admin@test.com',
            'username': 'p12_admin',
            'phone': '03001112233',
            'role_id': staff_env['role_ids']['Doctor'],
        },
        follow_redirects=True,
    )
    with app.app_context():
        assert db.session.get(User, staff_env['admin_id']).has_role('Admin') is True

    # Cross-clinic access is 404
    assert client.get(f'/admin/staff/{staff_env["other_user_id"]}/edit').status_code == 404
    assert client.post(f'/admin/staff/{staff_env["other_user_id"]}/deactivate').status_code == 404
    assert client.post(f'/admin/staff/{staff_env["other_user_id"]}/reset-password').status_code == 404

    # Deactivate doctor + verify old appointment keeps doctor
    client.post(f'/admin/staff/{staff_env["doctor_id"]}/deactivate', follow_redirects=True)
    with app.app_context():
        doc = db.session.get(User, staff_env['doctor_id'])
        assert doc.is_active is False
        assert db.session.get(Appointment, apt_id).doctor_id == staff_env['doctor_id']
        assert AuditLog.query.filter_by(entity_type='User', entity_id=doc.id, action='DEACTIVATE').first() is not None

    # Deactivated doctor cannot log in
    client.post('/auth/logout')
    resp_inactive = _login(client, 'p12_doc@test.com')
    assert b'deactivated or deleted' in resp_inactive.data

    # Admin reactivates & resets password
    _login(client, 'p12_admin@test.com')
    client.post(f'/admin/staff/{staff_env["doctor_id"]}/activate', follow_redirects=True)
    resp_reset = client.post(f'/admin/staff/{staff_env["doctor_id"]}/reset-password', follow_redirects=True)
    assert resp_reset.status_code == 200
    assert b'Temporary Credentials Ready' in resp_reset.data
    with app.app_context():
        doc = db.session.get(User, staff_env['doctor_id'])
        assert doc.is_active is True
        assert doc.must_change_password is True
        assert AuditLog.query.filter_by(entity_type='User', entity_id=doc.id, action='ACTIVATE').first() is not None
        assert AuditLog.query.filter_by(entity_type='User', entity_id=doc.id, action='RESET_PASSWORD').first() is not None


def test_doctor_schedule_crud_validation_and_hint(client, app, staff_env):
    doc_id = staff_env['doctor_id']

    # RBAC: non-admin gets 403
    _login(client, 'p12_doc@test.com')
    assert client.get('/admin/schedules/new').status_code == 403
    client.post('/auth/logout')

    _login(client, 'p12_admin@test.com')

    # Invalid time range: end <= start
    resp_bad_time = client.post(
        '/admin/schedules/new',
        data={
            'doctor_id': doc_id,
            'day_of_week': 0,
            'start_time': '17:00',
            'end_time': '09:00',
            'max_appointments': 10,
            'is_available': 'y',
        },
        follow_redirects=True,
    )
    assert b'End time must be after start time.' in resp_bad_time.data

    # Create Monday + copy to Wednesday (day 2)
    resp_ok = client.post(
        '/admin/schedules/new',
        data={
            'doctor_id': doc_id,
            'day_of_week': 0,
            'start_time': '09:00',
            'end_time': '13:00',
            'max_appointments': 1,
            'is_available': 'y',
            'copy_to_days': ['2'],
        },
        follow_redirects=True,
    )
    assert resp_ok.status_code == 200
    with app.app_context():
        shifts = DoctorSchedule.query.filter_by(doctor_id=doc_id, deleted_at=None).all()
        days = sorted(s.day_of_week for s in shifts)
        assert days == [0, 2]
        mon_shift_id = next(s.id for s in shifts if s.day_of_week == 0)

    # Overlap on Monday (10:00 - 12:00) rejected
    resp_overlap = client.post(
        '/admin/schedules/new',
        data={
            'doctor_id': doc_id,
            'day_of_week': 0,
            'start_time': '10:00',
            'end_time': '12:00',
            'max_appointments': 5,
            'is_available': 'y',
        },
        follow_redirects=True,
    )
    assert b'Overlapping shift detected' in resp_overlap.data

    # Schedule check hint endpoint: find next Monday & Tuesday
    from datetime import timedelta
    d = date.today()
    while d.weekday() != 0:
        d += timedelta(days=1)
    monday_str = d.isoformat()
    tuesday_str = (d + timedelta(days=1)).isoformat()

    # Within Monday 09:00-13:00 -> no warning
    r_ok = client.get(f'/appointments/api/schedule-check?doctor_id={doc_id}&date={monday_str}&time=10:00')
    assert r_ok.get_json()['warning'] is None

    # Outside Monday 09:00-13:00 -> warning
    r_out = client.get(f'/appointments/api/schedule-check?doctor_id={doc_id}&date={monday_str}&time=16:00')
    assert 'outside' in r_out.get_json()['warning']

    # Tuesday has no shift -> warning
    r_none = client.get(f'/appointments/api/schedule-check?doctor_id={doc_id}&date={tuesday_str}&time=10:00')
    assert 'Tuesday' in r_none.get_json()['warning']

    # Edit & delete schedule
    client.post(
        f'/admin/schedules/{mon_shift_id}/edit',
        data={
            'doctor_id': doc_id,
            'day_of_week': 0,
            'start_time': '09:00',
            'end_time': '14:00',
            'max_appointments': 15,
            'is_available': 'y',
        },
        follow_redirects=True,
    )
    with app.app_context():
        assert db.session.get(DoctorSchedule, mon_shift_id).max_appointments == 15

    client.post(f'/admin/schedules/{mon_shift_id}/delete', follow_redirects=True)
    with app.app_context():
        assert db.session.get(DoctorSchedule, mon_shift_id).is_deleted is True


def test_doctor_dropdown_excludes_admins_inactive_and_other_clinics(client, app, staff_env):
    from app.utils.staff import format_doctor_label, get_doctors

    with app.app_context():
        doc = db.session.get(User, staff_env['doctor_id'])
        if not doc.staff_profile:
            db.session.add(StaffProfile(user_id=doc.id, specialization='Cardiology', employee_id='EMP-TEST-DOC'))
        else:
            doc.staff_profile.specialization = 'Cardiology'
        doc.is_active = True
        db.session.commit()

        doctors = get_doctors(staff_env['clinic_id'])
        ids = [d.id for d in doctors]
        assert staff_env['doctor_id'] in ids
        assert staff_env['admin_id'] not in ids
        assert staff_env['staff_id'] not in ids
        assert staff_env['other_user_id'] not in ids
        assert format_doctor_label(doc) == 'Dr. Doctor Tester - Cardiology'

        # Allow admin as doctor explicitly
        clinic = db.session.get(Clinic, staff_env['clinic_id'])
        clinic.allow_admin_as_doctor = True
        db.session.commit()
        assert staff_env['admin_id'] in [d.id for d in get_doctors(staff_env['clinic_id'])]
        clinic.allow_admin_as_doctor = False

        # Inactive doctor excluded
        doc.is_active = False
        db.session.commit()
        assert staff_env['doctor_id'] not in [d.id for d in get_doctors(staff_env['clinic_id'])]
        doc.is_active = True
        db.session.commit()

    # Check /appointments/new and /lookup/doctor
    _login(client, 'p12_admin@test.com')
    resp_apt = client.get('/appointments/new')
    assert resp_apt.status_code == 200
    assert b'Dr. Doctor Tester - Cardiology' in resp_apt.data
    assert b'Dr. Admin Tester' not in resp_apt.data

    resp_lookup = client.get('/lookup/doctor')
    assert resp_lookup.status_code == 200
    items = resp_lookup.get_json()['results']
    lookup_ids = [item['id'] for item in items]
    assert staff_env['doctor_id'] in lookup_ids
    assert staff_env['admin_id'] not in lookup_ids
    assert staff_env['other_user_id'] not in lookup_ids


def test_staff_ui_filters_and_weekday_names(client, app, staff_env):
    _login(client, 'p12_admin@test.com')
    client.post(
        '/admin/schedules/new',
        data={
            'doctor_id': staff_env['doctor_id'],
            'day_of_week': 1,
            'start_time': '09:00',
            'end_time': '12:00',
            'max_appointments': 10,
            'is_available': 'y',
        },
        follow_redirects=True,
    )

    resp = client.get('/admin/staff')
    assert resp.status_code == 200
    assert b'Add staff' in resp.data
    assert b'Doctors' in resp.data
    assert b'Front desk' in resp.data
    assert b'Admins' in resp.data
    assert b'Inactive' in resp.data
    assert b'Reset password' in resp.data
    assert b'Tuesday' in resp.data
    assert b'Day 1' not in resp.data

    resp_docs = client.get('/admin/staff?role=Doctors')
    assert resp_docs.status_code == 200
    assert b'p12_doc' in resp_docs.data
    assert b'p12_staff' not in resp_docs.data
