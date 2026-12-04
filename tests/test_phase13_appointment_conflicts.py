from datetime import date, datetime, time, timedelta

import pytest

from app.extensions import db
from app.models import (
    Appointment,
    AppointmentStatusHistory,
    AppointmentType,
    AuditLog,
    Clinic,
    DoctorSchedule,
    Owner,
    Pet,
    QueueToken,
    Role,
    Room,
    Species,
    User,
    UserRole,
)


@pytest.fixture
def conflict_env(app):
    with app.app_context():
        clinic = Clinic.query.first()
        if not clinic:
            clinic = Clinic(
                name='Conflict Test Clinic',
                currency='PKR',
                subscription_plan='Enterprise',
                subscription_status='active',
                max_users=50,
                max_pets=1000,
            )
            db.session.add(clinic)
        else:
            clinic.subscription_status = 'active'
            clinic.max_users = 50
        db.session.flush()

        other_clinic = Clinic(
            name='Other Conflict Clinic',
            currency='PKR',
            subscription_plan='Enterprise',
            subscription_status='active',
        )
        db.session.add(other_clinic)
        db.session.flush()

        roles = {}
        for rname in ['Admin', 'Doctor', 'Receptionist', 'User']:
            r = Role.query.filter_by(name=rname).first()
            if not r:
                r = Role(name=rname)
                db.session.add(r)
                db.session.flush()
            roles[rname] = r

        def _mk_user(email, username, rname, cid):
            u = User.query.filter_by(email=email).first()
            if not u:
                u = User(
                    clinic_id=cid,
                    email=email,
                    username=username,
                    first_name=rname,
                    last_name='User',
                    phone='03001112233',
                    is_active=True,
                )
                u.set_password('Pass1234!')
                db.session.add(u)
                db.session.flush()
                db.session.add(UserRole(user_id=u.id, role_id=roles[rname].id))
            return u

        admin = _mk_user('c_admin@test.com', 'c_admin', 'Admin', clinic.id)
        doc1 = _mk_user('c_doc1@test.com', 'c_doc1', 'Doctor', clinic.id)
        doc2 = _mk_user('c_doc2@test.com', 'c_doc2', 'Doctor', clinic.id)
        staff_u = _mk_user('c_staff@test.com', 'c_staff', 'Receptionist', clinic.id)
        owner_u = _mk_user('c_user@test.com', 'c_user', 'User', clinic.id)
        other_doc = _mk_user('c_other_doc@test.com', 'c_other_doc', 'Doctor', other_clinic.id)

        sp = Species.query.first() or Species(name='Canine')
        db.session.add(sp)
        db.session.flush()

        owner = Owner(clinic_id=clinic.id, first_name='Sara', last_name='Ali', phone='03001234567')
        db.session.add(owner)
        db.session.flush()

        pet1 = Pet(owner_id=owner.id, species_id=sp.id, name='Buddy', gender='Male')
        pet2 = Pet(owner_id=owner.id, species_id=sp.id, name='Luna', gender='Female')
        db.session.add_all([pet1, pet2])

        room1 = Room(clinic_id=clinic.id, room_number='Exam-1', room_type='Exam', is_available=True)
        db.session.add(room1)

        apt_type = AppointmentType(name='Consult 30m', duration_minutes=30, base_fee=1500)
        db.session.add(apt_type)
        db.session.commit()

        return {
            'clinic_id': clinic.id,
            'other_clinic_id': other_clinic.id,
            'admin_id': admin.id,
            'doc1_id': doc1.id,
            'doc2_id': doc2.id,
            'staff_id': staff_u.id,
            'user_id': owner_u.id,
            'other_doc_id': other_doc.id,
            'pet1_id': pet1.id,
            'pet2_id': pet2.id,
            'room1_id': room1.id,
            'type_id': apt_type.id,
        }


def _login(client, email):
    return client.post('/auth/login', data={'email': email, 'password': 'Pass1234!'}, follow_redirects=True)


def _book(client, env, pet_id, doctor_id, apt_date, apt_time, room_id=0, reason='Checkup', is_override=False, override_reason=''):
    data = {
        'pet_id': pet_id,
        'doctor_id': doctor_id,
        'clinic_id': env['clinic_id'],
        'room_id': room_id,
        'appointment_type_id': env['type_id'],
        'appointment_date': apt_date.isoformat(),
        'appointment_time': apt_time,
        'reason': reason,
        'notes': '',
    }
    if is_override:
        data['is_override'] = 'y'
        data['override_reason'] = override_reason
    return client.post('/appointments/new', data=data, follow_redirects=True)


def test_overlaps_back_to_back_pet_room_and_friendly_error(client, app, conflict_env):
    _login(client, 'c_staff@test.com')
    tomorrow = date.today() + timedelta(days=1)

    # Book doc1 10:00-10:30 for pet1 in room1
    r1 = _book(client, conflict_env, conflict_env['pet1_id'], conflict_env['doc1_id'], tomorrow, '10:00', room_id=conflict_env['room1_id'])
    assert r1.status_code == 200
    assert b'Appointment booked successfully' in r1.data

    # Exact overlap (10:00) for doc1 with pet2 -> friendly error (HTTP 200, form data preserved, free chips)
    r_exact = _book(client, conflict_env, conflict_env['pet2_id'], conflict_env['doc1_id'], tomorrow, '10:00', reason='PreserveMe')
    assert r_exact.status_code == 200
    assert b'Doctor schedule conflict' in r_exact.data
    assert b'PreserveMe' in r_exact.data
    assert b'Next free slots' in r_exact.data

    # Partial overlap (10:15) for doc1 with pet2 -> blocked
    r_partial = _book(client, conflict_env, conflict_env['pet2_id'], conflict_env['doc1_id'], tomorrow, '10:15')
    assert b'Doctor schedule conflict' in r_partial.data

    # Back-to-back (10:30) for doc1 with pet2 -> allowed!
    r_b2b = _book(client, conflict_env, conflict_env['pet2_id'], conflict_env['doc1_id'], tomorrow, '10:30')
    assert b'Appointment booked successfully' in r_b2b.data

    # Same pet overlap (pet1 at 10:15 with doc2) -> blocked!
    r_pet = _book(client, conflict_env, conflict_env['pet1_id'], conflict_env['doc2_id'], tomorrow, '10:15')
    assert b'Patient overlap' in r_pet.data

    # Room overlap (doc2 + pet2 at 10:00 in room1) -> blocked!
    r_room = _book(client, conflict_env, conflict_env['pet2_id'], conflict_env['doc2_id'], tomorrow, '10:00', room_id=conflict_env['room1_id'])
    assert b'Room schedule conflict' in r_room.data

    # Different doctor + different pet + no room at 10:00 -> allowed!
    r_diff_doc = _book(client, conflict_env, conflict_env['pet2_id'], conflict_env['doc2_id'], tomorrow, '10:00', room_id=0)
    assert b'Appointment booked successfully' in r_diff_doc.data


def test_edit_ignores_self_cancelled_reusable_and_reactivation_recheck(client, app, conflict_env):
    _login(client, 'c_staff@test.com')
    tomorrow = date.today() + timedelta(days=2)

    _book(client, conflict_env, conflict_env['pet1_id'], conflict_env['doc1_id'], tomorrow, '09:00')
    with app.app_context():
        apt1 = Appointment.query.filter_by(doctor_id=conflict_env['doc1_id'], appointment_date=tomorrow, appointment_time=time(9, 0)).first()
        apt1_id = apt1.id

    # Edit apt1 notes at same time -> allowed (ignores itself)
    r_edit = client.post(
        f'/appointments/{apt1_id}/edit',
        data={
            'pet_id': conflict_env['pet1_id'],
            'doctor_id': conflict_env['doc1_id'],
            'clinic_id': conflict_env['clinic_id'],
            'room_id': 0,
            'appointment_type_id': conflict_env['type_id'],
            'appointment_date': tomorrow.isoformat(),
            'appointment_time': '09:00',
            'reason': 'Updated reason',
            'notes': 'Updated notes',
        },
        follow_redirects=True,
    )
    assert b'updated successfully' in r_edit.data

    # Cancel apt1 -> slot becomes reusable
    client.post(f'/appointments/{apt1_id}/cancel', follow_redirects=True)
    r_reuse = _book(client, conflict_env, conflict_env['pet2_id'], conflict_env['doc1_id'], tomorrow, '09:00')
    assert b'Appointment booked successfully' in r_reuse.data

    # Reactivating cancelled apt1 while 09:00 is now taken -> blocked!
    r_reactivate = client.post(
        f'/appointments/{apt1_id}/status',
        data={'new_status': 'Scheduled', 'notes': 'Try reactivate'},
        follow_redirects=True,
    )
    assert b'Cannot reactivate appointment' in r_reactivate.data
    with app.app_context():
        assert db.session.get(Appointment, apt1_id).status == 'Cancelled'


def test_past_time_duration_snapshot_and_override_permissions(client, app, conflict_env):
    tomorrow = date.today() + timedelta(days=3)
    yesterday = date.today() - timedelta(days=1)

    _login(client, 'c_staff@test.com')
    # Past date rejected
    r_past = _book(client, conflict_env, conflict_env['pet1_id'], conflict_env['doc1_id'], yesterday, '10:00')
    assert b'cannot be in the past' in r_past.data

    # Editing notes of an already-past appointment still works
    with app.app_context():
        past_apt = Appointment(
            clinic_id=conflict_env['clinic_id'],
            pet_id=conflict_env['pet1_id'],
            doctor_id=conflict_env['doc1_id'],
            appointment_type_id=conflict_env['type_id'],
            appointment_date=yesterday,
            appointment_time=time(11, 0),
            duration_minutes=30,
            status='Scheduled',
        )
        db.session.add(past_apt)
        db.session.commit()
        past_id = past_apt.id

    r_past_edit = client.post(
        f'/appointments/{past_id}/edit',
        data={
            'pet_id': conflict_env['pet1_id'],
            'doctor_id': conflict_env['doc1_id'],
            'clinic_id': conflict_env['clinic_id'],
            'room_id': 0,
            'appointment_type_id': conflict_env['type_id'],
            'appointment_date': yesterday.isoformat(),
            'appointment_time': '11:00',
            'reason': 'Updated past reason',
            'notes': 'Late notes',
        },
        follow_redirects=True,
    )
    assert b'updated successfully' in r_past_edit.data

    # Book 30m at 10:00, then change AppointmentType duration to 60m -> 10:30 still allowed because snapshot is 30m!
    _book(client, conflict_env, conflict_env['pet1_id'], conflict_env['doc1_id'], tomorrow, '10:00')
    with app.app_context():
        t = db.session.get(AppointmentType, conflict_env['type_id'])
        t.duration_minutes = 60
        db.session.commit()

    r_snap = _book(client, conflict_env, conflict_env['pet2_id'], conflict_env['doc1_id'], tomorrow, '10:30')
    assert b'Appointment booked successfully' in r_snap.data

    # Staff/Receptionist CANNOT use emergency override (403)
    r_staff_ovr = _book(
        client,
        conflict_env,
        conflict_env['pet2_id'],
        conflict_env['doc1_id'],
        tomorrow,
        '10:00',
        is_override=True,
        override_reason='Urgent',
    )
    assert r_staff_ovr.status_code == 403
    client.post('/auth/logout')

    # Admin CAN override with reason (using a pet without overlap) -> creates appointment, logs audit & status history
    with app.app_context():
        sp = Species.query.first()
        owner = Owner.query.filter_by(clinic_id=conflict_env['clinic_id']).first()
        pet3 = Pet(owner_id=owner.id, species_id=sp.id, name='Rocky', gender='Male')
        db.session.add(pet3)
        db.session.commit()
        pet3_id = pet3.id

    _login(client, 'c_admin@test.com')
    r_adm_ovr = _book(
        client,
        conflict_env,
        pet3_id,
        conflict_env['doc1_id'],
        tomorrow,
        '10:00',
        is_override=True,
        override_reason='Emergency trauma case',
    )
    assert r_adm_ovr.status_code == 200
    assert b'Appointment booked successfully' in r_adm_ovr.data
    with app.app_context():
        ovr_apt = Appointment.query.filter_by(doctor_id=conflict_env['doc1_id'], appointment_date=tomorrow, is_override=True).first()
        assert ovr_apt is not None
        assert ovr_apt.override_reason == 'Emergency trauma case'
        assert AuditLog.query.filter_by(entity_type='Appointment', entity_id=ovr_apt.id, action='CREATE').first().details.endswith('[OVERRIDE: Emergency trauma case]')
        assert 'Emergency trauma case' in AppointmentStatusHistory.query.filter_by(appointment_id=ovr_apt.id).first().notes


def test_slots_endpoint_and_queue_token_uniqueness(client, app, conflict_env):
    # Unauthenticated / User gets redirected or 403
    assert client.get('/appointments/slots').status_code in (302, 401)
    _login(client, 'c_user@test.com')
    assert client.get('/appointments/slots').status_code == 200
    client.post('/auth/logout')

    _login(client, 'c_staff@test.com')
    target = date.today() + timedelta(days=4)
    with app.app_context():
        t = db.session.get(AppointmentType, conflict_env['type_id'])
        t.duration_minutes = 30
        db.session.add(
            DoctorSchedule(
                clinic_id=conflict_env['clinic_id'],
                doctor_id=conflict_env['doc1_id'],
                day_of_week=target.weekday(),
                start_time=time(9, 0),
                end_time=time(11, 0),
                max_appointments=10,
                is_available=True,
            )
        )
        db.session.commit()

    _book(client, conflict_env, conflict_env['pet1_id'], conflict_env['doc1_id'], target, '09:30')
    _book(client, conflict_env, conflict_env['pet2_id'], conflict_env['doc2_id'], target, '09:30')

    resp = client.get(f"/appointments/slots?doctor_id={conflict_env['doc1_id']}&date={target.isoformat()}&type_id={conflict_env['type_id']}")
    assert resp.status_code == 200
    slots = resp.get_json()['slots']
    by_time = {s['time']: s['available'] for s in slots}
    assert by_time['09:00'] is True
    assert by_time['09:30'] is False
    assert by_time['10:00'] is True

    # Queue tokens on same clinic & date are unique
    with app.app_context():
        tokens = QueueToken.query.filter_by(clinic_id=conflict_env['clinic_id'], token_date=target).all()
        nums = [t.token_number for t in tokens]
        assert len(nums) == len(set(nums)) == 2


def test_concurrent_booking_exactly_one_succeeds(app, conflict_env):
    target = date.today() + timedelta(days=5)
    c1 = app.test_client()
    c2 = app.test_client()
    _login(c1, 'c_staff@test.com')
    _login(c2, 'c_staff@test.com')

    r1 = _book(c1, conflict_env, conflict_env['pet1_id'], conflict_env['doc1_id'], target, '15:00')
    r2 = _book(c2, conflict_env, conflict_env['pet2_id'], conflict_env['doc1_id'], target, '15:00')

    assert (b'Appointment booked successfully' in r1.data) is True
    assert (b'Appointment booked successfully' in r2.data) is False
    assert b'Doctor schedule conflict' in r2.data
    with app.app_context():
        booked = Appointment.query_active().filter_by(
            clinic_id=conflict_env['clinic_id'],
            doctor_id=conflict_env['doc1_id'],
            appointment_date=target,
            appointment_time=time(15, 0),
        ).count()
        assert booked == 1


def test_walk_in_hardening_conflicts_override_tokens_and_integrity_error(client, app, monkeypatch, conflict_env):
    from sqlalchemy.exc import IntegrityError

    target = date.today() + timedelta(days=6)
    _login(client, 'c_staff@test.com')

    # Book scheduled appointment for doc1 at 12:00
    r_sched = _book(client, conflict_env, conflict_env['pet1_id'], conflict_env['doc1_id'], target, '12:00')
    assert b'Appointment booked successfully' in r_sched.data

    # Walk-in for doc1 at 12:00 -> friendly error + next free slots, NOT 500
    r_walk_conflict = client.post('/appointments/walk-in', data={
        'pet_id': conflict_env['pet2_id'],
        'doctor_id': conflict_env['doc1_id'],
        'clinic_id': conflict_env['clinic_id'],
        'room_id': 0,
        'appointment_type_id': conflict_env['type_id'],
        'appointment_date': target.isoformat(),
        'appointment_time': '12:00',
        'reason': 'Walk-in fever',
    }, follow_redirects=True)
    assert r_walk_conflict.status_code == 200
    assert b'Doctor schedule conflict' in r_walk_conflict.data
    assert b'Next free slots' in r_walk_conflict.data

    # Staff cannot override on walk-in
    r_walk_staff_ovr = client.post('/appointments/walk-in', data={
        'pet_id': conflict_env['pet2_id'],
        'doctor_id': conflict_env['doc1_id'],
        'clinic_id': conflict_env['clinic_id'],
        'room_id': 0,
        'appointment_type_id': conflict_env['type_id'],
        'appointment_date': target.isoformat(),
        'appointment_time': '12:00',
        'reason': 'Walk-in fever',
        'is_override': 'y',
        'override_reason': 'Staff override try',
    }, follow_redirects=True)
    assert r_walk_staff_ovr.status_code == 403

    # Two walk-ins at 13:00 (doc1 and doc2) get distinct tokens and Checked-In status
    r_w1 = client.post('/appointments/walk-in', data={
        'pet_id': conflict_env['pet1_id'],
        'doctor_id': conflict_env['doc1_id'],
        'clinic_id': conflict_env['clinic_id'],
        'room_id': 0,
        'appointment_type_id': conflict_env['type_id'],
        'appointment_date': target.isoformat(),
        'appointment_time': '13:00',
        'reason': 'Walk-in 1',
    }, follow_redirects=True)
    assert b'Appointment booked successfully' in r_w1.data

    r_w2 = client.post('/appointments/walk-in', data={
        'pet_id': conflict_env['pet2_id'],
        'doctor_id': conflict_env['doc2_id'],
        'clinic_id': conflict_env['clinic_id'],
        'room_id': 0,
        'appointment_type_id': conflict_env['type_id'],
        'appointment_date': target.isoformat(),
        'appointment_time': '13:00',
        'reason': 'Walk-in 2',
    }, follow_redirects=True)
    assert b'Appointment booked successfully' in r_w2.data

    with app.app_context():
        tokens = QueueToken.query.filter_by(clinic_id=conflict_env['clinic_id'], token_date=target).all()
        assert len(tokens) == 3
        assert len({t.token_number for t in tokens}) == 3

    client.post('/auth/logout')

    # Doctor CAN override on walk-in
    _login(client, 'c_doc1@test.com')
    with app.app_context():
        sp = Species.query.first()
        owner = Owner.query.filter_by(clinic_id=conflict_env['clinic_id']).first()
        pet_walk = Pet(owner_id=owner.id, species_id=sp.id, name='WalkOvr', gender='Female')
        db.session.add(pet_walk)
        db.session.commit()
        pet_walk_id = pet_walk.id

    r_doc_ovr = client.post('/appointments/walk-in', data={
        'pet_id': pet_walk_id,
        'doctor_id': conflict_env['doc1_id'],
        'clinic_id': conflict_env['clinic_id'],
        'room_id': 0,
        'appointment_type_id': conflict_env['type_id'],
        'appointment_date': target.isoformat(),
        'appointment_time': '12:00',
        'reason': 'Emergency walk-in',
        'is_override': 'y',
        'override_reason': 'Acute respiratory distress',
    }, follow_redirects=True)
    assert r_doc_ovr.status_code == 200
    assert b'Appointment booked successfully' in r_doc_ovr.data

    # Simulated IntegrityError (uq_appointments_doctor_no_overlap) -> friendly form, NOT 500
    orig_commit = db.session.commit

    def _raise_overlap():
        raise IntegrityError('INSERT', {}, Exception('uq_appointments_doctor_no_overlap'))

    monkeypatch.setattr(db.session, 'commit', _raise_overlap)
    r_int = client.post('/appointments/walk-in', data={
        'pet_id': pet_walk_id,
        'doctor_id': conflict_env['doc2_id'],
        'clinic_id': conflict_env['clinic_id'],
        'room_id': 0,
        'appointment_type_id': conflict_env['type_id'],
        'appointment_date': target.isoformat(),
        'appointment_time': '16:00',
        'reason': 'Race test',
    }, follow_redirects=True)
    monkeypatch.setattr(db.session, 'commit', orig_commit)
    assert r_int.status_code == 200
    assert b'just booked by another user' in r_int.data
