import pytest
from app.extensions import db
from app.models import Clinic, Role, User, UserRole, Owner, Pet, Species


@pytest.fixture
def ui_users(app):
    with app.app_context():
        clinic = Clinic.query.first()
        if not clinic:
            clinic = Clinic(name="PetCare Smoke Clinic", currency="PKR")
            db.session.add(clinic)
            db.session.commit()

        for role_name in ["Admin", "Doctor", "Staff", "Receptionist", "User"]:
            if not Role.query.filter(Role.name.ilike(role_name)).first():
                db.session.add(Role(name=role_name))
        db.session.commit()

        accounts = [
            ("ui_admin@petcare360.com", "ui_admin", "Admin"),
            ("ui_doctor@petcare360.com", "ui_doctor", "Doctor"),
            ("ui_staff@petcare360.com", "ui_staff", "Receptionist"),
            ("ui_user@petcare360.com", "ui_user", "User"),
        ]
        for email, username, role_name in accounts:
            user = User.query.filter_by(email=email).first()
            if not user:
                user = User(email=email, username=username, first_name=role_name, last_name="Tester", clinic_id=clinic.id)
                db.session.add(user)
            user.set_password("Secret1234!")
            db.session.flush()
            role = Role.query.filter(Role.name.ilike(role_name)).first()
            if not any(r.name.lower() == role_name.lower() for r in user.roles):
                db.session.add(UserRole(user_id=user.id, role_id=role.id))

        owner = Owner.query.filter_by(email="ui_user@petcare360.com").first()
        if not owner:
            owner = Owner(
                clinic_id=clinic.id,
                first_name="UI",
                last_name="Owner",
                phone="03001112233",
                email="ui_user@petcare360.com",
            )
            db.session.add(owner)

        db.session.commit()
    yield


def _login(client, email):
    resp = client.post(
        "/auth/login",
        data={"email": email, "password": "Secret1234!"},
        follow_redirects=True,
    )
    assert resp.status_code == 200


def test_public_auth_and_saas_ui(client, ui_users):
    for path, marker in [
        ("/auth/login", b"login-split"),
        ("/auth/register", b"auth-card"),
    ]:
        resp = client.get(path)
        assert resp.status_code == 200, f"Unexpected status for {path}: {resp.status_code}"
        assert marker in resp.data, f"Missing {marker!r} on {path}"

    _login(client, "ui_admin@petcare360.com")
    resp_404 = client.get("/non-existent-ui-route")
    assert resp_404.status_code == 404
    assert b"error-card" in resp_404.data
    resp_pricing = client.get("/pricing")
    assert resp_pricing.status_code == 200
    assert b"pricing-card-featured" in resp_pricing.data
    client.post("/auth/logout")


@pytest.mark.parametrize(
    "email,paths",
    [
        (
            "ui_admin@petcare360.com",
            [
                "/",
                "/patients/",
                "/pets/",
                "/owners/",
                "/appointments/",
                "/medical/",
                "/vaccination/",
                "/pharmacy/",
                "/lab/",
                "/lab/tests",
                "/billing/",
                "/billing/charges",
                "/billing/reports/daily-closing",
                "/reports/",
                "/admin/staff",
                "/admin/services",
                "/admin/vets",
                "/admin/settings",
                "/admin/audit-logs",
                "/admin/recycle-bin",
                "/auth/profile",
            ],
        ),
        (
            "ui_doctor@petcare360.com",
            [
                "/",
                "/patients/",
                "/pets/",
                "/appointments/",
                "/medical/",
                "/vaccination/",
                "/lab/",
                "/auth/profile",
            ],
        ),
        (
            "ui_staff@petcare360.com",
            [
                "/",
                "/patients/",
                "/pets/",
                "/owners/",
                "/appointments/",
                "/billing/",
                "/auth/profile",
            ],
        ),
        (
            "ui_user@petcare360.com",
            [
                "/",
                "/pets/",
                "/appointments/",
                "/auth/profile",
            ],
        ),
    ],
)
def test_role_pages_render_ui_shell(client, ui_users, email, paths):
    _login(client, email)
    for path in paths:
        resp = client.get(path, follow_redirects=True)
        assert resp.status_code == 200, f"{email} GET {path} returned {resp.status_code}"
        assert b"page-title" in resp.data, f"{email} GET {path} missing .page-title"
    client.post("/auth/logout")


def test_appointment_button_consistency(client, app, ui_users):
    with app.app_context():
        clinic = Clinic.query.first()
        species = Species.query.first()
        if not species:
            species = Species(name="Canine")
            db.session.add(species)
            db.session.flush()
        owner = Owner.query.filter_by(email="ui_user@petcare360.com").first()
        pet = Pet.query.filter_by(owner_id=owner.id).first()
        if not pet:
            pet = Pet(
                owner_id=owner.id,
                species_id=species.id,
                name="SmokeBuddy",
                gender="Male",
            )
            db.session.add(pet)
            db.session.commit()
        pet_id = pet.id

    # Staff dashboard: exactly one /appointments/new link inside page content (.page-wrap)
    _login(client, "ui_staff@petcare360.com")
    resp_staff = client.get("/", follow_redirects=True)
    assert resp_staff.status_code == 200
    page_html = resp_staff.data.split(b"</header>", 1)[1]
    assert page_html.count(b'href="/appointments/new"') == 1
    assert b"New appointment" in page_html
    assert b"Book Consultation" not in page_html
    client.post("/auth/logout")

    # Admin pet dossier: contains /appointments/new?pet_id= and "Book visit"
    _login(client, "ui_admin@petcare360.com")
    resp_pet = client.get(f"/pets/{pet_id}", follow_redirects=True)
    assert resp_pet.status_code == 200
    assert f'/appointments/new?pet_id={pet_id}'.encode() in resp_pet.data
    assert b"Book visit" in resp_pet.data
    client.post("/auth/logout")


def test_billing_checkout_and_error_403_ui(client, app, ui_users):
    from datetime import date, time
    from app.models import Appointment, AppointmentType

    with app.app_context():
        clinic = Clinic.query.first()
        species = Species.query.first() or Species(name="Canine")
        db.session.add(species)
        db.session.flush()
        owner = Owner.query.filter_by(email="ui_user@petcare360.com").first()
        pet = Pet.query.filter_by(owner_id=owner.id).first()
        if not pet:
            pet = Pet(owner_id=owner.id, species_id=species.id, name="CheckoutBuddy", gender="Male")
            db.session.add(pet)
            db.session.flush()
        doc = User.query.filter_by(email="ui_doctor@petcare360.com").first()
        apt_type = AppointmentType.query.first() or AppointmentType(name="Consult", duration_minutes=30, base_fee=500)
        db.session.add(apt_type)
        db.session.flush()
        apt = Appointment(
            clinic_id=clinic.id,
            pet_id=pet.id,
            doctor_id=doc.id,
            appointment_type_id=apt_type.id,
            appointment_date=date.today(),
            appointment_time=time(10, 0),
            status="Checked-In",
        )
        db.session.add(apt)
        db.session.commit()
        apt_id = apt.id

    _login(client, "ui_user@petcare360.com")
    resp_403 = client.get("/admin/staff")
    assert resp_403.status_code == 403
    assert b"error-card" in resp_403.data
    client.post("/auth/logout")

    _login(client, "ui_admin@petcare360.com")
    resp_checkout = client.get(f"/billing/checkout/{apt_id}", follow_redirects=True)
    assert resp_checkout.status_code == 200
    assert b"page-title" in resp_checkout.data
    client.post("/auth/logout")


def test_admin_sidebar_order_vets_redirect_and_staff_shortcuts(client, app, ui_users):
    with app.app_context():
        doc = User.query.filter_by(email="ui_doctor@petcare360.com").first()
        doc_role = Role.query.filter_by(name="Doctor").first()
        doc_id = doc.id
        doc_role_id = doc_role.id

    # Admin sees "Staff & Doctors" before "Clinical Care", no "Veterinarians (Vets)",
    # and sees "Manage staff" in topbar dropdown + "Add staff" on dashboard.
    _login(client, "ui_admin@petcare360.com")
    resp_dash = client.get("/", follow_redirects=True)
    assert resp_dash.status_code == 200
    html = resp_dash.data.decode("utf-8")
    sidebar_html = html.split("</nav>", 1)[0]
    assert "Staff &amp; Doctors" in sidebar_html
    assert "Veterinarians (Vets)" not in sidebar_html
    assert sidebar_html.index("Staff &amp; Doctors") < sidebar_html.index("Clinical Care")
    assert "Manage staff" in html
    assert "Add staff" in html
    assert 'href="/admin/staff/new"' in html
    assert 'href="/patients/"' in html
    assert "&#34;/patients/&#34;" not in html

    # /admin/vets redirects to /admin/staff?role=Doctor
    r_vets = client.get("/admin/vets", follow_redirects=False)
    assert r_vets.status_code == 302
    assert "/admin/staff?role=Doctor" in r_vets.headers["Location"]
    r_vets_follow = client.get("/admin/vets", follow_redirects=True)
    assert r_vets_follow.status_code == 200
    assert b"page-title" in r_vets_follow.data

    # /admin/vets/new redirects to /admin/staff/new?role=Doctor with Doctor preselected
    r_vnew = client.get("/admin/vets/new", follow_redirects=False)
    assert r_vnew.status_code == 302
    assert "/admin/staff/new?role=Doctor" in r_vnew.headers["Location"]
    r_vnew_follow = client.get("/admin/vets/new", follow_redirects=True)
    assert r_vnew_follow.status_code == 200
    assert f'<option selected value="{doc_role_id}">Doctor</option>'.encode() in r_vnew_follow.data or f'value="{doc_role_id}"'.encode() in r_vnew_follow.data

    # /admin/vets/<id>/edit redirects to /admin/staff/<id>/edit
    r_vedit = client.get(f"/admin/vets/{doc_id}/edit", follow_redirects=False)
    assert r_vedit.status_code == 302
    assert f"/admin/staff/{doc_id}/edit" in r_vedit.headers["Location"]
    client.post("/auth/logout")

    # Doctor, Staff, and User do not see Admin sidebar or staff shortcuts
    for email in ("ui_doctor@petcare360.com", "ui_staff@petcare360.com", "ui_user@petcare360.com"):
        _login(client, email)
        resp = client.get("/", follow_redirects=True)
        assert resp.status_code == 200
        assert b"Staff &amp; Doctors" not in resp.data
        assert b"Manage staff" not in resp.data
        assert b"Add staff" not in resp.data
        client.post("/auth/logout")
