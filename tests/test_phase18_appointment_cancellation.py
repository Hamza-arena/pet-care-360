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
    PatientNotification,
    Pet,
    Role,
    Species,
    User,
    UserRole,
)
from app.utils.appointments import get_doctor_day_slots


@pytest.fixture
def cancel_world(app):
    with app.app_context():
        clinic = Clinic(name="Cancel Clinic", phone="+92 51 111 0000", currency="PKR", is_active=True, cancellation_notice_hours=0)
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
            u = User(clinic_id=clinic.id, email=email, username=username, first_name=first, last_name=last, is_active=True)
            u.set_password("Pass1234!")
            db.session.add(u)
            db.session.flush()
            db.session.add(UserRole(user_id=u.id, role_id=roles[role_name].id))
            return u

        staff = _mk("can_staff@test.com", "can_staff", "Desk", "Staff", "Receptionist")
        doc = _mk("can_doc@test.com", "can_doc", "Ahmed", "Khan", "Doctor")
        u1 = _mk("can_owner1@test.com", "can_owner1", "Sara", "One", "User")
        u2 = _mk("can_owner2@test.com", "can_owner2", "Ali", "Two", "User")

        o1 = Owner(clinic_id=clinic.id, first_name="Sara", last_name="One", phone="03001110001", email="can_owner1@test.com")
        o2 = Owner(clinic_id=clinic.id, first_name="Ali", last_name="Two", phone="03001110002", email="can_owner2@test.com")
        db.session.add_all([o1, o2])
        db.session.flush()

        sp = Species.query.first() or Species(name="Dog")
        if not sp.id:
            db.session.add(sp)
            db.session.flush()

        p1 = Pet(owner_id=o1.id, name="Bruno", species_id=sp.id, gender="Male")
        p2 = Pet(owner_id=o2.id, name="Coco", species_id=sp.id, gender="Female")
        db.session.add_all([p1, p2])
        db.session.flush()

        atype = AppointmentType.query.first() or AppointmentType(name="Consultation", duration_minutes=30)
        if not atype.id:
            db.session.add(atype)
            db.session.flush()

        future_day = date.today() + timedelta(days=3)
        db.session.add(DoctorSchedule(clinic_id=clinic.id, doctor_id=doc.id, day_of_week=future_day.weekday(), start_time=time(9, 0), end_time=time(12, 0), is_available=True))
        db.session.commit()

        yield {
            "clinic_id": clinic.id,
            "staff": staff.email,
            "doc_id": doc.id,
            "u1": u1.email,
            "u2": u2.email,
            "p1_id": p1.id,
            "p2_id": p2.id,
            "atype_id": atype.id,
            "future_day": future_day,
        }


def _login(client, email):
    resp = client.post("/auth/login", data={"email": email, "password": "Pass1234!"}, follow_redirects=True)
    assert resp.status_code == 200


def test_patient_cancellation_slot_release_notifications_and_guards(app, client, cancel_world, monkeypatch):
    cid = cancel_world["clinic_id"]
    doc_id = cancel_world["doc_id"]
    future_day = cancel_world["future_day"]

    with app.app_context():
        apt_future = Appointment(
            clinic_id=cid,
            pet_id=cancel_world["p1_id"],
            doctor_id=doc_id,
            appointment_type_id=cancel_world["atype_id"],
            appointment_date=future_day,
            appointment_time=time(10, 0),
            duration_minutes=30,
            status="Scheduled",
            reason="Wellness Check",
        )
        apt_completed = Appointment(
            clinic_id=cid,
            pet_id=cancel_world["p1_id"],
            doctor_id=doc_id,
            appointment_type_id=cancel_world["atype_id"],
            appointment_date=future_day,
            appointment_time=time(11, 0),
            duration_minutes=30,
            status="Completed",
            reason="Done",
        )
        apt_past = Appointment(
            clinic_id=cid,
            pet_id=cancel_world["p1_id"],
            doctor_id=doc_id,
            appointment_type_id=cancel_world["atype_id"],
            appointment_date=date.today() - timedelta(days=1),
            appointment_time=time(10, 0),
            duration_minutes=30,
            status="Scheduled",
            reason="Missed",
        )
        db.session.add_all([apt_future, apt_completed, apt_past])
        db.session.commit()
        f_id, comp_id, past_id = apt_future.id, apt_completed.id, apt_past.id

        # Verify 10:00 is currently occupied
        slots_before = {s["time"]: s["available"] for s in get_doctor_day_slots(cid, doc_id, future_day)}
        assert slots_before["10:00"] is False

    # Owner 2 cannot cancel Owner 1's appointment (403)
    _login(client, cancel_world["u2"])
    assert client.post(f"/appointments/{f_id}/cancel").status_code == 403
    client.post("/auth/logout")

    # Owner 1 cannot cancel Completed or Past appointment
    _login(client, cancel_world["u1"])
    r_comp = client.post(f"/appointments/{comp_id}/cancel", follow_redirects=True)
    assert b"Completed or in-progress appointments cannot be cancelled" in r_comp.data

    r_past = client.post(f"/appointments/{past_id}/cancel", follow_redirects=True)
    assert b"Past appointments cannot be cancelled online" in r_past.data

    # Owner 1 cancels future appointment with reason -> succeeds, releases slot, notifies patient & doctor
    r_ok = client.post(
        f"/appointments/{f_id}/cancel",
        data={"reason": "Pet recovered"},
        follow_redirects=True,
    )
    assert r_ok.status_code == 200
    assert b"has been successfully cancelled" in r_ok.data
    assert b"Pet recovered" in r_ok.data

    # Repeated cancel is rejected cleanly without duplicate history
    r_dup = client.post(f"/appointments/{f_id}/cancel", follow_redirects=True)
    assert b"already cancelled" in r_dup.data

    with app.app_context():
        apt = db.session.get(Appointment, f_id)
        assert apt.status == "Cancelled"
        assert apt.cancellation_reason == "Pet recovered"
        assert apt.cancelled_at is not None
        assert AppointmentStatusHistory.query.filter_by(appointment_id=f_id, new_status="Cancelled").count() == 1
        assert AuditLog.query.filter_by(action="CANCEL", entity_id=f_id).count() == 1
        # Patient in-app + email + Doctor in-app
        assert PatientNotification.query.filter_by(appointment_id=f_id, channel="in_app").count() == 2
        assert PatientNotification.query.filter_by(appointment_id=f_id, channel="email", status="sent").count() == 1

        # Released 10:00 slot is now available!
        slots_after = {s["time"]: s["available"] for s in get_doctor_day_slots(cid, doc_id, future_day)}
        assert slots_after["10:00"] is True

    client.post("/auth/logout")

    # Another patient (Owner 2) books the released 10:00 slot!
    _login(client, cancel_world["u2"])
    r_rebook = client.post(
        "/appointments/new",
        data={
            "pet_id": cancel_world["p2_id"],
            "doctor_id": doc_id,
            "clinic_id": cid,
            "appointment_type_id": cancel_world["atype_id"],
            "appointment_date": future_day.isoformat(),
            "appointment_time": "10:00",
            "reason": "Booking released slot",
        },
        follow_redirects=False,
    )
    assert r_rebook.status_code == 302


def test_notice_period_policy_staff_override_and_email_failure(app, client, cancel_world, monkeypatch):
    cid = cancel_world["clinic_id"]
    doc_id = cancel_world["doc_id"]
    soon_dt = datetime.now() + timedelta(hours=1)

    with app.app_context():
        clinic = db.session.get(Clinic, cid)
        clinic.cancellation_notice_hours = 4
        apt_soon = Appointment(
            clinic_id=cid,
            pet_id=cancel_world["p1_id"],
            doctor_id=doc_id,
            appointment_type_id=cancel_world["atype_id"],
            appointment_date=soon_dt.date(),
            appointment_time=soon_dt.time().replace(second=0, microsecond=0),
            duration_minutes=30,
            status="Scheduled",
            reason="Urgent",
        )
        db.session.add(apt_soon)
        db.session.commit()
        soon_id = apt_soon.id

    # Owner 1 blocked by 4-hour notice policy
    _login(client, cancel_world["u1"])
    r_pol = client.post(f"/appointments/{soon_id}/cancel", follow_redirects=True)
    assert b"at least 4 hour(s) notice" in r_pol.data
    client.post("/auth/logout")

    # Staff can cancel on behalf of patient even inside notice window, and email failure is tracked gracefully
    class FailingMailer:
        def send_email(self, *args, **kwargs):
            raise RuntimeError("Mail server down")

    monkeypatch.setattr("app.services.recommendations.get_notification_service", lambda: FailingMailer())
    _login(client, cancel_world["staff"])
    r_staff = client.post(
        f"/appointments/{soon_id}/cancel",
        data={"reason": "Owner called front desk"},
        follow_redirects=True,
    )
    assert r_staff.status_code == 200
    assert b"successfully cancelled" in r_staff.data

    with app.app_context():
        failed = PatientNotification.query.filter_by(appointment_id=soon_id, channel="email", status="failed").first()
        assert failed is not None
        assert "Mail server down" in failed.error_message
