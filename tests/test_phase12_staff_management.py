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
    assert b'Staff limit reached' in resp_limit.data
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

    # Deactivate doctor with upcoming appointment -> prompts for reassignment first
    resp_prompt = client.post(f'/admin/staff/{staff_env["doctor_id"]}/deactivate', follow_redirects=True)
    assert resp_prompt.status_code == 200
    assert b'Upcoming Appointments for Dr.' in resp_prompt.data

    # Flag upcoming appointments and deactivate
    client.post(
        f'/admin/staff/{staff_env["doctor_id"]}/deactivate',
        data={'reassignment_action': 'flag'},
        follow_redirects=True,
    )
    with app.app_context():
        doc = db.session.get(User, staff_env['doctor_id'])
        assert doc.is_active is False
        apt_row = db.session.get(Appointment, apt_id)
        assert apt_row.doctor_id == staff_env['doctor_id']
        assert apt_row.needs_reassignment is True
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


def test_remove_staff_recycle_bin_and_reassign_conflicts(client, app, staff_env):
    with app.app_context():
        clinic = db.session.get(Clinic, staff_env['clinic_id'])
        doc_role = Role.query.filter_by(name='Doctor').first()
        doc2 = User.query.filter_by(email='p12_doc2@test.com').first()
        if not doc2:
            doc2 = User(
                clinic_id=clinic.id,
                email='p12_doc2@test.com',
                username='p12_doc2',
                first_name='Second',
                last_name='Doc',
                phone='03002223344',
                is_active=True,
            )
            doc2.set_password('Pass1234!')
            db.session.add(doc2)
            db.session.flush()
            db.session.add(UserRole(user_id=doc2.id, role_id=doc_role.id))

        sp = Species.query.first() or Species(name='Canine')
        db.session.add(sp)
        db.session.flush()
        apt_type = AppointmentType.query.first() or AppointmentType(name='Consult', base_fee=500, duration_minutes=30)
        db.session.add(apt_type)
        db.session.flush()
        owner = Owner(clinic_id=clinic.id, first_name='Zara', last_name='Khan', phone='03005556677')
        db.session.add(owner)
        db.session.flush()
        pet = Pet(owner_id=owner.id, species_id=sp.id, name='Milo', gender='Male')
        db.session.add(pet)
        db.session.flush()

        # Book doc2 at 11:00 today (creates a conflict for reassigning 11:00 from doc1)
        apt_doc2 = Appointment(
            clinic_id=clinic.id,
            pet_id=pet.id,
            doctor_id=doc2.id,
            appointment_type_id=apt_type.id,
            appointment_date=date.today(),
            appointment_time=time(11, 0),
            status='Scheduled',
        )
        # Book doc1 at 11:00 (will conflict) and 14:00 (will succeed)
        apt_conflict = Appointment(
            clinic_id=clinic.id,
            pet_id=pet.id,
            doctor_id=staff_env['doctor_id'],
            appointment_type_id=apt_type.id,
            appointment_date=date.today(),
            appointment_time=time(11, 0),
            status='Scheduled',
        )
        apt_ok = Appointment(
            clinic_id=clinic.id,
            pet_id=pet.id,
            doctor_id=staff_env['doctor_id'],
            appointment_type_id=apt_type.id,
            appointment_date=date.today(),
            appointment_time=time(14, 0),
            status='Scheduled',
        )
        db.session.add_all([apt_doc2, apt_conflict, apt_ok])
        db.session.commit()
        doc2_id = doc2.id
        apt_conflict_id = apt_conflict.id
        apt_ok_id = apt_ok.id

    _login(client, 'p12_admin@test.com')

    # Remove doc1 -> reassign to doc2
    resp_rm = client.post(
        f'/admin/staff/{staff_env["doctor_id"]}/remove',
        data={'reassignment_action': 'reassign', 'target_doctor_id': doc2_id},
        follow_redirects=True,
    )
    assert resp_rm.status_code == 200

    with app.app_context():
        doc1 = db.session.get(User, staff_env['doctor_id'])
        assert doc1.is_deleted is True
        assert doc1.is_active is False
        assert db.session.get(Appointment, apt_ok_id).doctor_id == doc2_id
        assert db.session.get(Appointment, apt_ok_id).needs_reassignment is False
        assert db.session.get(Appointment, apt_conflict_id).doctor_id == staff_env['doctor_id']
        assert db.session.get(Appointment, apt_conflict_id).needs_reassignment is True

    # Appears in Recycle Bin (users tab)
    resp_bin = client.get('/admin/recycle-bin?tab=users')
    assert resp_bin.status_code == 200
    assert b'p12_doc' in resp_bin.data

    # Purge blocked because doc1 has appointment history
    resp_purge = client.post(f'/admin/recycle-bin/purge/user/{staff_env["doctor_id"]}', follow_redirects=True)
    assert b'Cannot permanently purge a user with clinical, billing, or audit history' in resp_purge.data

    # Restore from Recycle Bin
    client.post(f'/admin/recycle-bin/restore/user/{staff_env["doctor_id"]}', follow_redirects=True)
    with app.app_context():
        doc1 = db.session.get(User, staff_env['doctor_id'])
        assert doc1.is_deleted is False
        assert doc1.is_active is True


def test_doctor_leave_crud_slots_and_reassignment(client, app, staff_env):
    from datetime import timedelta
    from app.models.clinic import DoctorLeave, DoctorSchedule
    from app.utils.appointments import get_doctor_day_slots

    doc_id = staff_env['doctor_id']
    clinic_id = staff_env['clinic_id']
    leave_day = date.today() + timedelta(days=3)

    # Non-admin (Doctor) gets 403 on leave routes
    _login(client, 'p12_doc@test.com')
    assert client.get('/admin/leaves/new').status_code == 403
    assert client.post('/admin/leaves/new', data={'doctor_id': doc_id}).status_code == 403
    client.post('/auth/logout')

    _login(client, 'p12_admin@test.com')

    # Invalid range: end_date < start_date
    resp_bad = client.post(
        '/admin/leaves/new',
        data={
            'doctor_id': doc_id,
            'start_date': leave_day.isoformat(),
            'end_date': (leave_day - timedelta(days=1)).isoformat(),
            'reason': 'Invalid',
        },
        follow_redirects=True,
    )
    assert b'End date must be on or after start date.' in resp_bad.data

    # Give doc a DoctorSchedule on leave_day's weekday so slots exist before leave
    with app.app_context():
        sched = DoctorSchedule(
            clinic_id=clinic_id,
            doctor_id=doc_id,
            day_of_week=leave_day.weekday(),
            start_time=time(9, 0),
            end_time=time(12, 0),
            max_appointments=5,
            is_available=True,
        )
        db.session.add(sched)
        db.session.commit()
        assert len(get_doctor_day_slots(clinic_id, doc_id, leave_day)) > 0

    # Create valid leave
    resp_ok = client.post(
        '/admin/leaves/new',
        data={
            'doctor_id': doc_id,
            'start_date': leave_day.isoformat(),
            'end_date': (leave_day + timedelta(days=1)).isoformat(),
            'reason': 'Annual Conference',
        },
        follow_redirects=True,
    )
    assert resp_ok.status_code == 200
    assert b'Leave recorded for Dr.' in resp_ok.data
    assert b'Annual Conference' in resp_ok.data

    # Duplicate overlapping leave rejected
    resp_dup = client.post(
        '/admin/leaves/new',
        data={
            'doctor_id': doc_id,
            'start_date': leave_day.isoformat(),
            'end_date': leave_day.isoformat(),
            'reason': 'Overlap',
        },
        follow_redirects=True,
    )
    assert b'already has leave recorded overlapping those dates' in resp_dup.data

    # Slots endpoint & helper return empty on leave day; schedule-check warns
    with app.app_context():
        assert get_doctor_day_slots(clinic_id, doc_id, leave_day) == []
        leave_row = DoctorLeave.query_active().filter_by(doctor_id=doc_id).first()
        assert leave_row is not None
        leave_id = leave_row.id

    r_slots = client.get(f'/appointments/slots?doctor_id={doc_id}&date={leave_day.isoformat()}')
    assert r_slots.status_code == 200
    assert r_slots.get_json()['slots'] == []

    r_chk = client.get(f'/appointments/api/schedule-check?doctor_id={doc_id}&date={leave_day.isoformat()}&time=10:00')
    assert r_chk.status_code == 200
    assert 'leave' in (r_chk.get_json()['warning'] or '').lower()

    # strict_schedule_mode blocks booking on leave day
    with app.app_context():
        c1 = db.session.get(Clinic, clinic_id)
        c1.strict_schedule_mode = True
        sp = Species(name='Cat_L')
        at = AppointmentType(name='Checkup_L', duration_minutes=30, base_fee=30.0)
        db.session.add_all([sp, at])
        db.session.flush()
        owner = Owner(clinic_id=c1.id, first_name='Sara', last_name='Ali', phone='03007778899')
        db.session.add(owner)
        db.session.flush()
        pet = Pet(owner_id=owner.id, species_id=sp.id, name='Luna', gender='Female')
        db.session.add(pet)
        db.session.commit()
        pet_id, at_id = pet.id, at.id

    resp_strict = client.post(
        '/appointments/new',
        data={
            'pet_id': pet_id,
            'doctor_id': doc_id,
            'clinic_id': clinic_id,
            'room_id': 0,
            'appointment_type_id': at_id,
            'appointment_date': leave_day.isoformat(),
            'appointment_time': '10:00',
            'reason': 'Should block',
            'notes': '',
        },
        follow_redirects=True,
    )
    assert resp_strict.status_code == 200
    assert b'leave' in resp_strict.data.lower()

    # Delete leave -> slots return
    resp_del = client.post(f'/admin/leaves/{leave_id}/delete', follow_redirects=True)
    assert resp_del.status_code == 200
    with app.app_context():
        assert db.session.get(DoctorLeave, leave_id).is_deleted is True
        assert len(get_doctor_day_slots(clinic_id, doc_id, leave_day)) > 0

    # Create an active appointment on future_day, then add leave -> reassignment prompt + flag
    future_day = date.today() + timedelta(days=5)
    with app.app_context():
        apt = Appointment(
            clinic_id=clinic_id,
            pet_id=pet_id,
            doctor_id=doc_id,
            appointment_type_id=at_id,
            appointment_date=future_day,
            appointment_time=time(10, 0),
            status='Scheduled',
        )
        db.session.add(apt)
        db.session.commit()
        apt_id = apt.id

    resp_prompt = client.post(
        '/admin/leaves/new',
        data={
            'doctor_id': doc_id,
            'start_date': future_day.isoformat(),
            'end_date': future_day.isoformat(),
            'reason': 'Sick Day',
        },
    )
    assert resp_prompt.status_code == 200
    assert b'needs_reassignment' in resp_prompt.data or b'Reassign' in resp_prompt.data

    resp_flag = client.post(
        '/admin/leaves/new',
        data={
            'doctor_id': doc_id,
            'start_date': future_day.isoformat(),
            'end_date': future_day.isoformat(),
            'reason': 'Sick Day',
            'reassignment_action': 'flag',
        },
        follow_redirects=True,
    )
    assert resp_flag.status_code == 200
    assert b'Leave recorded for Dr.' in resp_flag.data
    with app.app_context():
        assert db.session.get(Appointment, apt_id).needs_reassignment is True

