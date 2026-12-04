from datetime import date, time, timedelta
import pytest

from app.extensions import db
from app.models import (
    Appointment,
    AppointmentStatusHistory,
    AppointmentType,
    Clinic,
    DoctorSchedule,
    DoctorScheduleException,
    Owner,
    Pet,
    Role,
    Species,
    User,
    UserRole,
)
from app.utils.appointments import check_doctor_schedule_status, get_doctor_day_slots


@pytest.fixture
def exc_world(app):
    with app.app_context():
        clinic = Clinic(
            name="Exceptions Clinic",
            currency="PKR",
            is_active=True,
            strict_schedule_mode=True,
        )
        db.session.add(clinic)
        db.session.flush()

        roles = {}
        for rname in ("Admin", "Doctor", "Receptionist", "User"):
            r = Role.query.filter(Role.name.ilike(rname)).first()
            if not r:
                r = Role(name=rname)
                db.session.add(r)
                db.session.flush()
            roles[rname] = r

        def _mk(email, username, first, last, role_name):
            u = User(
                clinic_id=clinic.id,
                email=email,
                username=username,
                first_name=first,
                last_name=last,
                is_active=True,
            )
            u.set_password("Pass1234!")
            db.session.add(u)
            db.session.flush()
            db.session.add(UserRole(user_id=u.id, role_id=roles[role_name].id))
            return u

        admin = _mk("exc_admin@test.com", "exc_admin", "Sys", "Admin", "Admin")
        doc1 = _mk("exc_doc1@test.com", "exc_doc1", "Tariq", "DocOne", "Doctor")
        doc2 = _mk("exc_doc2@test.com", "exc_doc2", "Zara", "DocTwo", "Doctor")
        staff = _mk("exc_staff@test.com", "exc_staff", "Desk", "Staff", "Receptionist")
        owner_u = _mk("exc_owner@test.com", "exc_owner", "Pet", "Owner", "User")

        owner = Owner(
            clinic_id=clinic.id,
            first_name="Pet",
            last_name="Owner",
            phone="03005551234",
            email="exc_owner@test.com",
        )
        db.session.add(owner)
        db.session.flush()

        sp = Species.query.first()
        if not sp:
            sp = Species(name="Cat")
            db.session.add(sp)
            db.session.flush()

        pet = Pet(owner_id=owner.id, name="Whiskers", species_id=sp.id, gender="Female")
        db.session.add(pet)
        db.session.flush()

        atype = AppointmentType.query.first()
        if not atype:
            atype = AppointmentType(name="Consultation", duration_minutes=30)
            db.session.add(atype)
            db.session.flush()

        target_day = date.today() + timedelta(days=2)
        for doc in (doc1, doc2):
            db.session.add(DoctorSchedule(
                clinic_id=clinic.id,
                doctor_id=doc.id,
                day_of_week=target_day.weekday(),
                start_time=time(9, 0),
                end_time=time(13, 0),
                max_appointments=20,
                is_available=True,
            ))

        db.session.commit()
        yield {
            "clinic_id": clinic.id,
            "admin": admin.email,
            "doc1_id": doc1.id,
            "doc1_email": doc1.email,
            "doc2_id": doc2.id,
            "doc2_email": doc2.email,
            "staff": staff.email,
            "owner_u": owner_u.email,
            "pet_id": pet.id,
            "atype_id": atype.id,
            "target_day": target_day,
        }


def _login(client, email):
    resp = client.post("/auth/login", data={"email": email, "password": "Pass1234!"}, follow_redirects=True)
    assert resp.status_code == 200


def test_priority_rules_custom_extra_break_holiday_and_pending(app, exc_world):
    target_day = exc_world["target_day"]
    cid = exc_world["clinic_id"]
    d1 = exc_world["doc1_id"]

    with app.app_context():
        doc1 = db.session.get(User, d1)

        # Base Level 1 schedule: 09:00..13:00 (8 x 30m slots)
        base_slots = [s["time"] for s in get_doctor_day_slots(cid, d1, target_day)]
        assert base_slots == ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30", "12:00", "12:30"]

        # Pending exception must NOT affect slots
        pending_ex = DoctorScheduleException(
            clinic_id=cid,
            doctor_id=d1,
            exception_type="full_day_leave",
            start_date=target_day,
            end_date=target_day,
            status="Pending",
        )
        db.session.add(pending_ex)
        db.session.commit()
        assert len(get_doctor_day_slots(cid, d1, target_day)) == 8

        # Approved extra_hours (13:00..14:00) extends slots; extra_break (10:00..11:00) removes 10:00, 10:30
        ex_extra = DoctorScheduleException(
            clinic_id=cid,
            doctor_id=d1,
            exception_type="extra_hours",
            start_date=target_day,
            end_date=target_day,
            start_time=time(13, 0),
            end_time=time(14, 0),
            status="Approved",
        )
        ex_break = DoctorScheduleException(
            clinic_id=cid,
            doctor_id=d1,
            exception_type="extra_break",
            start_date=target_day,
            end_date=target_day,
            start_time=time(10, 0),
            end_time=time(11, 0),
            reason="Team Case Review",
            status="Approved",
        )
        db.session.add_all([ex_extra, ex_break])
        db.session.commit()

        slots_after = [s["time"] for s in get_doctor_day_slots(cid, d1, target_day)]
        assert "10:00" not in slots_after
        assert "10:30" not in slots_after
        assert "13:00" in slots_after
        assert "13:30" in slots_after

        warn, strict = check_doctor_schedule_status(cid, doc1, target_day, time(10, 15))
        assert strict is True
        assert "Additional Break Period" in warn

        # custom_hours replaces Level 1 (09:00..13:00) with 14:00..16:00
        ex_custom = DoctorScheduleException(
            clinic_id=cid,
            doctor_id=d1,
            exception_type="custom_hours",
            start_date=target_day,
            end_date=target_day,
            start_time=time(14, 0),
            end_time=time(16, 0),
            status="Approved",
        )
        db.session.add(ex_custom)
        db.session.commit()
        slots_custom = [s["time"] for s in get_doctor_day_slots(cid, d1, target_day)]
        assert slots_custom == ["13:00", "13:30", "14:00", "14:30", "15:00", "15:30"]

        # Clinic-wide public_holiday overrides everything -> []
        ex_holiday = DoctorScheduleException(
            clinic_id=cid,
            doctor_id=None,
            exception_type="public_holiday",
            start_date=target_day,
            end_date=target_day,
            reason="National Holiday",
            status="Approved",
        )
        db.session.add(ex_holiday)
        db.session.commit()
        assert get_doctor_day_slots(cid, d1, target_day) == []
        h_warn, h_strict = check_doctor_schedule_status(cid, doc1, target_day, time(14, 0))
        assert h_strict is True
        assert "Public Holiday" in h_warn


def test_doctor_request_approval_and_permissions(client, app, exc_world):
    target_day = exc_world["target_day"]

    # Pet Owner gets 403 on schedule-exceptions
    _login(client, exc_world["owner_u"])
    assert client.get("/admin/schedule-exceptions").status_code == 403
    assert client.get("/admin/schedule-exceptions/new").status_code == 403
    client.post("/auth/logout")

    # Doctor submits a Pending partial-day leave request
    _login(client, exc_world["doc1_email"])
    resp = client.post(
        "/admin/schedule-exceptions/new",
        data={
            "doctor_id": exc_world["doc1_id"],
            "exception_type": "partial_day_leave",
            "start_date": target_day.isoformat(),
            "end_date": target_day.isoformat(),
            "start_time": "11:00",
            "end_time": "12:00",
            "reason": "Medical seminar",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302

    with app.app_context():
        ex = DoctorScheduleException.query.filter_by(doctor_id=exc_world["doc1_id"]).first()
        assert ex is not None
        assert ex.status == "Pending"
        ex_id = ex.id

    # Doctor cannot self-approve
    assert client.post(f"/admin/schedule-exceptions/{ex_id}/approve").status_code == 403
    client.post("/auth/logout")

    # Doctor 2 cannot edit or cancel Doctor 1's request
    _login(client, exc_world["doc2_email"])
    assert client.get(f"/admin/schedule-exceptions/{ex_id}/edit").status_code == 403
    assert client.post(f"/admin/schedule-exceptions/{ex_id}/cancel").status_code == 403
    client.post("/auth/logout")

    # Admin approves Doctor 1's request
    _login(client, exc_world["admin"])
    app_resp = client.post(f"/admin/schedule-exceptions/{ex_id}/approve", follow_redirects=False)
    assert app_resp.status_code == 302
    with app.app_context():
        ex = db.session.get(DoctorScheduleException, ex_id)
        assert ex.status == "Approved"
        assert ex.reviewed_by is not None


def test_exception_conflict_resolution_preserves_appointments(client, app, exc_world):
    target_day = exc_world["target_day"]
    with app.app_context():
        apt = Appointment(
            clinic_id=exc_world["clinic_id"],
            pet_id=exc_world["pet_id"],
            doctor_id=exc_world["doc1_id"],
            appointment_type_id=exc_world["atype_id"],
            appointment_date=target_day,
            appointment_time=time(10, 0),
            duration_minutes=30,
            status="Scheduled",
            reason="Checkup",
        )
        db.session.add(apt)
        db.session.commit()
        apt_id = apt.id

    _login(client, exc_world["admin"])
    # Creating full_day_leave overlapping booked appointment shows conflict resolution page
    r1 = client.post(
        "/admin/schedule-exceptions/new",
        data={
            "doctor_id": exc_world["doc1_id"],
            "exception_type": "full_day_leave",
            "start_date": target_day.isoformat(),
            "end_date": target_day.isoformat(),
            "reason": "Emergency",
        },
    )
    assert r1.status_code == 200
    assert b"Conflicting Appointment(s) Detected" in r1.data

    # Confirming with reassign moves appointment to Doctor 2
    r2 = client.post(
        "/admin/schedule-exceptions/new",
        data={
            "doctor_id": exc_world["doc1_id"],
            "exception_type": "full_day_leave",
            "start_date": target_day.isoformat(),
            "end_date": target_day.isoformat(),
            "reason": "Emergency",
            "conflict_action": "reassign",
            "reassign_doctor_id": exc_world["doc2_id"],
        },
        follow_redirects=False,
    )
    assert r2.status_code == 302

    with app.app_context():
        updated_apt = db.session.get(Appointment, apt_id)
        assert updated_apt.doctor_id == exc_world["doc2_id"]
        assert updated_apt.status == "Scheduled"
        ex = DoctorScheduleException.query.filter_by(doctor_id=exc_world["doc1_id"], status="Approved").first()
        assert ex is not None
