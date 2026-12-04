from datetime import date, time
import pytest

from app.extensions import db
from app.models import (
    Appointment,
    AppointmentType,
    Clinic,
    Owner,
    Pet,
    Role,
    Species,
    User,
    UserRole,
)


@pytest.fixture
def privacy_world(app):
    with app.app_context():
        clinic = Clinic(name="Privacy Clinic", currency="PKR", is_active=True)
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

        def _mk_user(email, username, first, last, role_name):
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

        admin = _mk_user("priv_admin@test.com", "priv_admin", "Sys", "Admin", "Admin")
        staff = _mk_user("priv_staff@test.com", "priv_staff", "Front", "Desk", "Receptionist")
        doc_a = _mk_user("priv_doc_a@test.com", "priv_doc_a", "Alice", "DocA", "Doctor")
        doc_b = _mk_user("priv_doc_b@test.com", "priv_doc_b", "Bob", "DocB", "Doctor")
        user_a = _mk_user("priv_owner_a@test.com", "priv_owner_a", "Owner", "Alpha", "User")
        user_b = _mk_user("priv_owner_b@test.com", "priv_owner_b", "Owner", "Beta", "User")

        owner_a = Owner(
            clinic_id=clinic.id,
            first_name="Owner",
            last_name="Alpha",
            phone="03001110001",
            email="priv_owner_a@test.com",
        )
        owner_b = Owner(
            clinic_id=clinic.id,
            first_name="Owner",
            last_name="Beta",
            phone="03001110002",
            email="priv_owner_b@test.com",
        )
        db.session.add_all([owner_a, owner_b])
        db.session.flush()

        sp = Species.query.first()
        if not sp:
            sp = Species(name="Cat")
            db.session.add(sp)
            db.session.flush()

        pet_a = Pet(owner_id=owner_a.id, name="MiloAlpha", species_id=sp.id, gender="Male")
        pet_b = Pet(owner_id=owner_b.id, name="LunaBeta", species_id=sp.id, gender="Female")
        db.session.add_all([pet_a, pet_b])
        db.session.flush()

        atype = AppointmentType.query.first()
        if not atype:
            atype = AppointmentType(name="Routine Consultation", duration_minutes=30)
            db.session.add(atype)
            db.session.flush()

        today = date.today()
        apt_b = Appointment(
            clinic_id=clinic.id,
            pet_id=pet_b.id,
            doctor_id=doc_b.id,
            appointment_type_id=atype.id,
            appointment_date=today,
            appointment_time=time(11, 0),
            status="Scheduled",
            reason="Beta Checkup",
        )
        apt_a = Appointment(
            clinic_id=clinic.id,
            pet_id=pet_a.id,
            doctor_id=doc_b.id,
            appointment_type_id=atype.id,
            appointment_date=today,
            appointment_time=time(10, 0),
            status="Scheduled",
            reason="Alpha Checkup",
        )
        db.session.add_all([apt_a, apt_b])
        db.session.commit()

        yield {
            "clinic_id": clinic.id,
            "doc_b_id": doc_b.id,
            "atype_id": atype.id,
            "pet_a_id": pet_a.id,
            "pet_b_id": pet_b.id,
            "apt_a_id": apt_a.id,
            "apt_b_id": apt_b.id,
            "admin": admin.email,
            "staff": staff.email,
            "doc_a": doc_a.email,
            "doc_b": doc_b.email,
            "user_a": user_a.email,
            "user_b": user_b.email,
        }


def _login(client, email):
    resp = client.post("/auth/login", data={"email": email, "password": "Pass1234!"}, follow_redirects=True)
    assert resp.status_code == 200


def test_pet_owner_only_sees_own_appointments_and_no_staff_buttons(client, privacy_world):
    _login(client, privacy_world["user_a"])

    resp = client.get("/appointments/?filter=all")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "MiloAlpha" in html
    assert "LunaBeta" not in html
    assert "Walk-in intake" not in html
    assert "Search patients, owners, phone..." not in html

    # Calendar view is also scoped
    cal = client.get("/appointments/?filter=all&view=calendar")
    assert cal.status_code == 200
    cal_html = cal.data.decode("utf-8")
    assert "MiloAlpha" in cal_html
    assert "LunaBeta" not in cal_html

    # Direct URL access to Owner A's appointment succeeds; Owner B's returns 403
    assert client.get(f"/appointments/{privacy_world['apt_a_id']}").status_code == 200
    assert client.get(f"/appointments/{privacy_world['apt_b_id']}").status_code == 403


def test_doctor_only_sees_assigned_appointments_and_no_fallback(client, privacy_world):
    # Doctor A has 0 appointments today; must NOT see Doctor B's appointments
    _login(client, privacy_world["doc_a"])

    dash = client.get("/")
    assert dash.status_code == 200
    dash_html = dash.data.decode("utf-8")
    assert "MiloAlpha" not in dash_html
    assert "LunaBeta" not in dash_html

    apts = client.get("/appointments/?filter=all")
    assert apts.status_code == 200
    apts_html = apts.data.decode("utf-8")
    assert "MiloAlpha" not in apts_html
    assert "LunaBeta" not in apts_html

    assert client.get(f"/appointments/{privacy_world['apt_b_id']}").status_code == 403


def test_staff_and_admin_see_all_clinic_appointments(client, privacy_world):
    for email in (privacy_world["staff"], privacy_world["admin"]):
        _login(client, email)
        resp = client.get("/appointments/?filter=all")
        assert resp.status_code == 200
        html = resp.data.decode("utf-8")
        assert "MiloAlpha" in html
        assert "LunaBeta" in html
        client.post("/auth/logout")


def test_pet_owner_can_book_own_appointment_but_not_others(client, privacy_world):
    from datetime import timedelta

    _login(client, privacy_world["user_a"])

    # Form loads for Pet Owner and lists only their own pet
    form_resp = client.get("/appointments/new")
    assert form_resp.status_code == 200
    form_html = form_resp.data.decode("utf-8")
    assert "MiloAlpha" in form_html
    assert "LunaBeta" not in form_html

    # Lookup API only returns own pets
    lookup_resp = client.get("/lookup/pet")
    assert lookup_resp.status_code == 200
    lookup_names = [r["text"] for r in lookup_resp.get_json()["results"]]
    assert any("MiloAlpha" in n for n in lookup_names)
    assert not any("LunaBeta" in n for n in lookup_names)

    # Slots API works for Pet Owner
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    slots_resp = client.get(f"/appointments/slots?doctor_id={privacy_world['doc_b_id']}&date={tomorrow}")
    assert slots_resp.status_code == 200

    # Booking for another owner's pet is blocked (403)
    bad_book = client.post(
        "/appointments/new",
        data={
            "pet_id": privacy_world["pet_b_id"],
            "doctor_id": privacy_world["doc_b_id"],
            "clinic_id": privacy_world["clinic_id"],
            "appointment_type_id": privacy_world["atype_id"],
            "appointment_date": tomorrow,
            "appointment_time": "14:00",
            "reason": "Unauthorized booking attempt",
        },
    )
    assert bad_book.status_code == 403

    # Booking for own pet succeeds
    good_book = client.post(
        "/appointments/new",
        data={
            "pet_id": privacy_world["pet_a_id"],
            "doctor_id": privacy_world["doc_b_id"],
            "clinic_id": privacy_world["clinic_id"],
            "appointment_type_id": privacy_world["atype_id"],
            "appointment_date": tomorrow,
            "appointment_time": "14:30",
            "reason": "Annual checkup for MiloAlpha",
        },
        follow_redirects=False,
    )
    assert good_book.status_code == 302

    # Staff-only endpoints remain 403 for Pet Owner
    assert client.get("/appointments/walk-in").status_code == 403
    assert client.get(f"/appointments/{privacy_world['apt_a_id']}/edit").status_code == 403
    assert client.post(f"/appointments/{privacy_world['apt_a_id']}/delete").status_code == 403
