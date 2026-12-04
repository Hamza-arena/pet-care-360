from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Appointment, AppointmentType, Clinic, Owner, Pet, Role, Species, User, UserRole


def _is_postgres(app) -> bool:
    with app.app_context():
        return db.engine.dialect.name == 'postgresql'


def test_postgresql_exclusion_constraint_trgm_and_search(client, app):
    if not _is_postgres(app):
        pytest.skip('PostgreSQL-only test')

    with app.app_context():
        clinic = Clinic(name='PG Clinic', currency='PKR', subscription_status='active')
        doc_role = Role.query.filter_by(name='Doctor').first() or Role(name='Doctor')
        db.session.add_all([clinic, doc_role])
        db.session.flush()

        doc = User(
            clinic_id=clinic.id,
            email='pg_doc@test.com',
            username='pg_doc',
            first_name='PG',
            last_name='Doctor',
            is_active=True,
        )
        doc.set_password('Pass1234!')
        sp = Species(name='Canine')
        owner = Owner(clinic_id=clinic.id, first_name='Zain', last_name='Ali', phone='03001112233')
        apt_type = AppointmentType(name='PG Consult', duration_minutes=30, base_fee=1000)
        db.session.add_all([doc, sp, owner, apt_type])
        db.session.flush()
        db.session.add(UserRole(user_id=doc.id, role_id=doc_role.id))
        pet = Pet(owner_id=owner.id, species_id=sp.id, name='Tiger', gender='Male')
        db.session.add(pet)
        db.session.commit()

        target_date = date.today() + timedelta(days=2)
        s1 = datetime.combine(target_date, time(10, 0))
        e1 = s1 + timedelta(minutes=30)

        a1 = Appointment(
            clinic_id=clinic.id,
            pet_id=pet.id,
            doctor_id=doc.id,
            appointment_type_id=apt_type.id,
            appointment_date=target_date,
            appointment_time=time(10, 0),
            duration_minutes=30,
            start_at=s1,
            end_at=e1,
            status='Scheduled',
        )
        db.session.add(a1)
        db.session.commit()

        # Overlapping active appointment at DB level raises IntegrityError (uq_appointments_doctor_no_overlap)
        a_overlap = Appointment(
            clinic_id=clinic.id,
            pet_id=pet.id,
            doctor_id=doc.id,
            appointment_type_id=apt_type.id,
            appointment_date=target_date,
            appointment_time=time(10, 15),
            duration_minutes=30,
            start_at=s1 + timedelta(minutes=15),
            end_at=e1 + timedelta(minutes=15),
            status='Scheduled',
        )
        db.session.add(a_overlap)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

        # is_override=True and Cancelled rows are allowed even when overlapping
        a_ovr = Appointment(
            clinic_id=clinic.id,
            pet_id=pet.id,
            doctor_id=doc.id,
            appointment_type_id=apt_type.id,
            appointment_date=target_date,
            appointment_time=time(10, 0),
            duration_minutes=30,
            start_at=s1,
            end_at=e1,
            status='Scheduled',
            is_override=True,
            override_reason='Emergency',
        )
        a_canc = Appointment(
            clinic_id=clinic.id,
            pet_id=pet.id,
            doctor_id=doc.id,
            appointment_type_id=apt_type.id,
            appointment_date=target_date,
            appointment_time=time(10, 0),
            duration_minutes=30,
            start_at=s1,
            end_at=e1,
            status='Cancelled',
        )
        # Back-to-back 10:30-11:00 allowed
        a_b2b = Appointment(
            clinic_id=clinic.id,
            pet_id=pet.id,
            doctor_id=doc.id,
            appointment_type_id=apt_type.id,
            appointment_date=target_date,
            appointment_time=time(10, 30),
            duration_minutes=30,
            start_at=e1,
            end_at=e1 + timedelta(minutes=30),
            status='Scheduled',
        )
        # Legacy NULL start_at row does not break exclusion constraint
        a_legacy = Appointment(
            clinic_id=clinic.id,
            pet_id=pet.id,
            doctor_id=doc.id,
            appointment_type_id=apt_type.id,
            appointment_date=target_date,
            appointment_time=time(10, 0),
            duration_minutes=30,
            start_at=None,
            end_at=None,
            status='Scheduled',
        )
        db.session.add_all([a_ovr, a_canc, a_b2b, a_legacy])
        db.session.commit()

        # Verify pg_trgm GIN indexes exist
        idx_rows = db.session.execute(
            text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
        ).fetchall()
        idx_names = {r[0] for r in idx_rows}
        assert 'ix_pets_name_trgm' in idx_names
        assert 'ix_owners_phone_trgm' in idx_names

    # Verify ILIKE search via /lookup/pet and /patients/ works on PostgreSQL
    client.post('/auth/login', data={'email': 'pg_doc@test.com', 'password': 'Pass1234!'})
    r_lookup = client.get('/lookup/pet?q=tig')
    assert r_lookup.status_code == 200
    assert any('Tiger' in item['text'] for item in r_lookup.get_json()['results'])

    r_patients = client.get('/patients/?q=zain')
    assert r_patients.status_code == 200
    assert b'Tiger' in r_patients.data
