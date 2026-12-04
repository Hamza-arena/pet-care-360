from datetime import date, time, timedelta
import pytest

from app.extensions import db
from app.models import (
    Appointment,
    AppointmentRescheduleRequest,
    AppointmentStatusHistory,
    AppointmentType,
    AuditLog,
    Clinic,
    DoctorSchedule,
    DoctorScheduleException,
    Owner,
    PatientNotification,
    Pet,
    Role,
    Species,
    StaffProfile,
    User,
    UserRole,
)
from app.services.recommendations import get_unavailability_alternatives, notify_affected_appointments_for_reschedule


@pytest.fixture
def rec_world(app):
    with app.app_context():
        clinic = Clinic(name="Rec Clinic", currency="PKR", is_active=True, strict_schedule_mode=True)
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

        def _mk(email, username, first, last, role_name, spec=None):
            u = User(clinic_id=clinic.id, email=email, username=username, first_name=first, last_name=last, is_active=True)
            u.set_password("Pass1234!")
            db.session.add(u)
            db.session.flush()
            db.session.add(UserRole(user_id=u.id, role_id=roles[role_name].id))
            if spec:
                db.session.add(StaffProfile(user_id=u.id, specialization=spec))
            return u

        admin = _mk("rec_admin@test.com", "rec_admin", "Sys", "Admin", "Admin")
        staff = _mk("rec_staff@test.com", "rec_staff", "Desk", "Staff", "Receptionist")
        doc_a = _mk("rec_doc_a@test.com", "rec_doc_a", "Ahmed", "Alpha", "Doctor", spec="Feline Medicine")
        doc_b = _mk("rec_doc_b@test.com", "rec_doc_b", "Bilal", "Beta", "Doctor", spec="Feline Medicine")
        doc_c = _mk("rec_doc_c@test.com", "rec_doc_c", "Sana", "Gamma", "Doctor", spec="Orthopedic Surgery")
        user_1 = _mk("rec_owner1@test.com", "rec_owner1", "Sara", "Owner1", "User")
        user_2 = _mk("rec_owner2@test.com", "rec_owner2", "Ali", "Owner2", "User")

        o1 = Owner(clinic_id=clinic.id, first_name="Sara", last_name="Owner1", phone="03001112201", email="rec_owner1@test.com")
        o2 = Owner(clinic_id=clinic.id, first_name="Ali", last_name="Owner2", phone="03001112202", email="rec_owner2@test.com")
        db.session.add_all([o1, o2])
        db.session.flush()

        sp = Species.query.first() or Species(name="Cat")
        if not sp.id:
            db.session.add(sp)
            db.session.flush()

        p1 = Pet(owner_id=o1.id, name="Misty", species_id=sp.id, gender="Female")
        p2 = Pet(owner_id=o2.id, name="Simba", species_id=sp.id, gender="Male")
        db.session.add_all([p1, p2])
        db.session.flush()

        atype_gen = AppointmentType(name="General Checkup", duration_minutes=30)
        atype_feline = AppointmentType(name="Feline Specialist Consult", duration_minutes=30, required_specialization="Feline Medicine")
        db.session.add_all([atype_gen, atype_feline])
        db.session.flush()

        day1 = date.today() + timedelta(days=3)
        day2 = day1 + timedelta(days=1)

        # Doctor A works day1 (leave) and day2 (free); Doc B & C work day1
        for d in (day1, day2):
            db.session.add(DoctorSchedule(clinic_id=clinic.id, doctor_id=doc_a.id, day_of_week=d.weekday(), start_time=time(9, 0), end_time=time(12, 0), is_available=True))
        db.session.add(DoctorSchedule(clinic_id=clinic.id, doctor_id=doc_b.id, day_of_week=day1.weekday(), start_time=time(9, 0), end_time=time(12, 0), is_available=True))
        db.session.add(DoctorSchedule(clinic_id=clinic.id, doctor_id=doc_c.id, day_of_week=day1.weekday(), start_time=time(9, 0), end_time=time(12, 0), is_available=True))

        db.session.commit()
        yield {
            "clinic_id": clinic.id,
            "admin": admin.email,
            "staff": staff.email,
            "doc_a_id": doc_a.id,
            "doc_b_id": doc_b.id,
            "doc_c_id": doc_c.id,
            "user_1": user_1.email,
            "user_2": user_2.email,
            "pet_1_id": p1.id,
            "pet_2_id": p2.id,
            "atype_gen_id": atype_gen.id,
            "atype_feline_id": atype_feline.id,
            "day1": day1,
            "day2": day2,
        }


def _login(client, email):
    resp = client.post("/auth/login", data={"email": email, "password": "Pass1234!"}, follow_redirects=True)
    assert resp.status_code == 200


def test_recommendations_engine_and_specialization_filtering(app, client, rec_world):
    cid = rec_world["clinic_id"]
    day1 = rec_world["day1"]
    with app.app_context():
        # Put Doctor A on full-day leave on day1
        db.session.add(DoctorScheduleException(
            clinic_id=cid,
            doctor_id=rec_world["doc_a_id"],
            exception_type="full_day_leave",
            start_date=day1,
            end_date=day1,
            reason="Conference",
            status="Approved",
        ))
        db.session.commit()

        # Feline Specialist Consult should recommend Doc B (Feline Medicine) and exclude Doc C (Orthopedic Surgery)
        res = get_unavailability_alternatives(
            clinic_id=cid,
            doctor_id=rec_world["doc_a_id"],
            target_date=day1,
            appointment_type_id=rec_world["atype_feline_id"],
            target_time=time(10, 0),
        )
        assert res["unavailable_reason"] is not None
        alt_ids = [d["id"] for d in res["alternative_doctors"]]
        assert rec_world["doc_b_id"] in alt_ids
        assert rec_world["doc_c_id"] not in alt_ids
        assert any(nd["date"] == rec_world["day2"].isoformat() for nd in res["next_available_dates"])

    # API endpoint returns JSON for logged-in Pet Owner
    _login(client, rec_world["user_1"])
    api_resp = client.get(
        f"/appointments/api/recommendations?doctor_id={rec_world['doc_a_id']}&date={day1.isoformat()}&type_id={rec_world['atype_feline_id']}&time=10:00"
    )
    assert api_resp.status_code == 200
    payload = api_resp.get_json()
    assert len(payload["alternative_doctors"]) == 1
    assert payload["alternative_doctors"][0]["id"] == rec_world["doc_b_id"]


def test_post_confirmation_reschedule_notifications_decline_and_race(app, client, rec_world, monkeypatch):
    cid = rec_world["clinic_id"]
    day1 = rec_world["day1"]
    day2 = rec_world["day2"]

    with app.app_context():
        apt1 = Appointment(
            clinic_id=cid,
            pet_id=rec_world["pet_1_id"],
            doctor_id=rec_world["doc_a_id"],
            appointment_type_id=rec_world["atype_gen_id"],
            appointment_date=day1,
            appointment_time=time(10, 0),
            duration_minutes=30,
            status="Scheduled",
            reason="Annual Checkup",
        )
        apt2 = Appointment(
            clinic_id=cid,
            pet_id=rec_world["pet_2_id"],
            doctor_id=rec_world["doc_a_id"],
            appointment_type_id=rec_world["atype_gen_id"],
            appointment_date=day1,
            appointment_time=time(11, 0),
            duration_minutes=30,
            status="Scheduled",
            reason="Vaccination",
        )
        db.session.add_all([apt1, apt2])
        db.session.commit()
        apt1_id, apt2_id = apt1.id, apt2.id

    # Admin applies emergency leave with "notify_reschedule"
    _login(client, rec_world["admin"])
    r1 = client.post(
        "/admin/schedule-exceptions/new",
        data={
            "doctor_id": rec_world["doc_a_id"],
            "exception_type": "emergency_unavailable",
            "start_date": day1.isoformat(),
            "end_date": day1.isoformat(),
            "reason": "Family Emergency",
        },
    )
    assert r1.status_code == 200
    assert b"Notify Patients" in r1.data

    r2 = client.post(
        "/admin/schedule-exceptions/new",
        data={
            "doctor_id": rec_world["doc_a_id"],
            "exception_type": "emergency_unavailable",
            "start_date": day1.isoformat(),
            "end_date": day1.isoformat(),
            "reason": "Family Emergency",
            "conflict_action": "notify_reschedule",
        },
        follow_redirects=False,
    )
    assert r2.status_code == 302

    with app.app_context():
        # Appointments remain Scheduled (not silently cancelled) & RescheduleRequests + Notifications created
        a1 = db.session.get(Appointment, apt1_id)
        assert a1.status == "Scheduled"
        assert a1.needs_reassignment is True
        assert AppointmentRescheduleRequest.query.filter_by(status="Pending_Patient").count() == 2
        assert PatientNotification.query.filter_by(channel="in_app", status="sent").count() == 2
        assert PatientNotification.query.filter_by(channel="email", status="sent").count() == 2

    client.post("/auth/logout")

    # Owner 1 chooses alternative Doctor B at 10:00 on day1
    _login(client, rec_world["user_1"])
    res_choose = client.post(
        f"/appointments/{apt1_id}/reschedule-choice",
        data={
            "action": "reschedule",
            "doctor_id": rec_world["doc_b_id"],
            "appointment_date": day1.isoformat(),
            "appointment_time": "10:00",
        },
        follow_redirects=False,
    )
    assert res_choose.status_code == 302
    with app.app_context():
        a1 = db.session.get(Appointment, apt1_id)
        assert a1.doctor_id == rec_world["doc_b_id"]
        assert a1.needs_reassignment is False
        req1 = AppointmentRescheduleRequest.query.filter_by(appointment_id=apt1_id).first()
        assert req1.status == "Rescheduled"
    client.post("/auth/logout")

    # Owner 2 declines all alternatives -> shows in Staff unresolved queue
    _login(client, rec_world["user_2"])
    res_dec = client.post(
        f"/appointments/{apt2_id}/reschedule-choice",
        data={"action": "decline", "response_note": "Call me after 5pm"},
        follow_redirects=False,
    )
    assert res_dec.status_code == 302
    client.post("/auth/logout")

    _login(client, rec_world["staff"])
    q_resp = client.get("/appointments/unresolved-reschedules")
    assert q_resp.status_code == 200
    assert b"Call me after 5pm" in q_resp.data

    # Test email delivery failure tracking gracefully
    class BrokenMailer:
        def send_email(self, *args, **kwargs):
            raise RuntimeError("SMTP connection refused")

    monkeypatch.setattr("app.services.recommendations.get_notification_service", lambda: BrokenMailer())
    with app.app_context():
        a2 = db.session.get(Appointment, apt2_id)
        notify_affected_appointments_for_reschedule([a2], "SMTP failure test")
        db.session.commit()
        failed_n = PatientNotification.query.filter_by(appointment_id=apt2_id, channel="email", status="failed").first()
        assert failed_n is not None
        assert "SMTP connection refused" in failed_n.error_message
