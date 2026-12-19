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


def test_homepage_is_pet_owner_first_with_two_doors(client, landing_seed):
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "Find a Clinic" in html
    assert "For Clinics" in html
    assert "Run your clinic without the register book" in html
    assert "Demo listings" in html
    # SaaS pricing must not be dumped on pet owners on the homepage.
    assert "PKR 15,000" not in html


def test_clinic_profile_keeps_full_clinic_landing(client, landing_seed):
    resp = client.get("/clinics/greenpaws-veterinary-clinic")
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


def test_find_a_clinic_and_demo_profile(client, landing_seed):
    resp = client.get("/find-a-clinic")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "maplibre" in html.lower()
    assert "Demo listing" in html
    assert "Use my location" in html

    profile = client.get("/clinics/demo-greenpaws-f7")
    assert profile.status_code == 200
    assert b"Book Appointment" in profile.data

    missing = client.get("/clinics/no-such-clinic")
    assert missing.status_code == 404


def test_for_clinics_marketing_and_pricing_reframe(client, landing_seed):
    resp = client.get("/for-clinics")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "Run your clinic without the register book" in html
    assert "PKR 5,000" in html
    assert "PKR 15,000" in html
    assert "Multi-branch" in html

    pricing = client.get("/pricing")
    assert pricing.status_code == 200
    assert b"based on clinic size" in pricing.data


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
    assert "/clinics/greenpaws-veterinary-clinic#contact" in good.headers.get("Location", "")

    with app.app_context():
        entry = AuditLog.query.filter_by(action="CONTACT_INQUIRY").order_by(AuditLog.id.desc()).first()
        assert entry is not None
        assert "Ali Raza" in entry.details
        assert "Vaccination Inquiry" in entry.details


def test_homepage_embeds_live_clinic_map(client, app, landing_seed):
    """Landing page merges the clinic map in-page (not just a link):
    hero search, embedded map section, shared clinic data, lazy init,
    full-map link; still no SaaS pricing for pet owners."""
    with app.app_context():
        clinic = Clinic.query.first()
        clinic.latitude, clinic.longitude = 33.7205, 73.0560
        db.session.commit()
        clinic_id = clinic.id

    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    # Hero search drives the embedded map on the same page.
    assert 'id="homeSearchForm"' in html
    assert 'id="homeAreaSearch"' in html
    assert 'data-home-area="F-7"' in html
    # Embedded map section with search, filters, list and lazy map.
    assert 'id="clinic-map-section"' in html
    assert 'id="clinicSearch"' in html
    assert 'id="clinicList"' in html
    assert 'id="clinicMap"' in html
    assert 'data-lazy-map="1"' in html
    assert 'data-filter="open-now"' in html
    assert 'data-filter="emergency"' in html
    assert "Use my location" in html
    assert "View full map" in html
    assert 'id="fullMapLink"' in html
    # Shared data/logic with /find-a-clinic, demo stays labelled.
    assert 'id="clinicData"' in html
    assert 'id="areaData"' in html
    assert "find-clinic.js" in html
    assert "maplibre" in html.lower()
    assert "Demo listing" in html
    assert "OpenFreeMap" in html
    # Real clinic is bookable from the landing map with clinic_id.
    assert f"clinic_id={clinic_id}" in html
    # Two-audience structure kept, no SaaS pricing leak.
    assert "For Clinics" in html
    assert "PKR 15,000" not in html
    assert "PKR 5,000" not in html
