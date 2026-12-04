import pytest
from app.extensions import db
from app.models import AuditLog, Clinic, ClinicService, Role, User, UserRole


@pytest.fixture
def landing_seed(app):
    with app.app_context():
        clinic = Clinic.query.first()
        if not clinic:
            clinic = Clinic(
                name="GreenPaws Veterinary Clinic",
                phone="+92 51 111 222 333",
                email="hello@greenpaws.test",
                address="123 Park Road",
                city="Islamabad",
                currency="PKR",
                is_active=True,
            )
            db.session.add(clinic)
            db.session.flush()

        svc = ClinicService.query.filter_by(clinic_id=clinic.id, name="Wellness Check").first()
        if not svc:
            svc = ClinicService(
                clinic_id=clinic.id,
                name="Wellness Check",
                category="Consultation",
                price=1500,
                duration_minutes=30,
                is_active=True,
            )
            db.session.add(svc)

        doc_role = Role.query.filter(Role.name.ilike("Doctor")).first()
        if not doc_role:
            doc_role = Role(name="Doctor")
            db.session.add(doc_role)
            db.session.flush()

        doc = User.query.filter_by(email="landing_doc@test.com").first()
        if not doc:
            doc = User(
                clinic_id=clinic.id,
                email="landing_doc@test.com",
                username="landing_doc",
                first_name="Sarah",
                last_name="Malik",
                is_active=True,
            )
            doc.set_password("Pass1234!")
            db.session.add(doc)
            db.session.flush()
            db.session.add(UserRole(user_id=doc.id, role_id=doc_role.id))

        db.session.commit()
    yield


def test_public_landing_page_renders_all_sections(client, landing_seed):
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "Book Appointment" in html
    assert "Explore Services" in html
    assert "Wellness Check" in html
    assert "Dr. Sarah Malik" in html
    assert "Mission, Vision &amp; Values" in html
    assert "Clinic Facilities" in html
    assert "Contact &amp; Opening Hours" in html
    assert "landing.css" in html


def test_dashboard_alias_requires_login(client, landing_seed):
    resp = client.get("/dashboard", follow_redirects=False)
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers.get("Location", "")


def test_contact_form_validation_and_submission(client, app, landing_seed):
    bad = client.post(
        "/contact",
        data={"name": "A", "email": "not-an-email", "subject": "Hi", "message": "short"},
    )
    assert bad.status_code == 400
    assert b"Please enter a valid email address." in bad.data

    good = client.post(
        "/contact",
        data={
            "name": "Ali Raza",
            "email": "ali@example.com",
            "phone": "03001234567",
            "subject": "Vaccination Inquiry",
            "message": "Hello, I would like to schedule a feline booster vaccination next week.",
        },
        follow_redirects=False,
    )
    assert good.status_code == 302
    assert "#contact" in good.headers.get("Location", "")

    with app.app_context():
        entry = AuditLog.query.filter_by(action="CONTACT_INQUIRY").order_by(AuditLog.id.desc()).first()
        assert entry is not None
        assert "Ali Raza" in entry.details
        assert "Vaccination Inquiry" in entry.details
