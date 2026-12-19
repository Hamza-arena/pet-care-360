"""Round 2: recall worklist, sample tour, review flow, area pages."""
from datetime import date, timedelta


def test_recall_worklist_requires_login(client):
    resp = client.get("/vaccination/recalls")
    assert resp.status_code in (302, 401)


def test_recall_worklist_shows_due_and_whatsapp(auth_client, app):
    from app.extensions import db
    from app.models import Owner, Pet, Species, VaccinationReminder, VaccineCatalog

    with app.app_context():
        species = Species(name="Cat")
        owner = Owner(first_name="Test", last_name="Owner", phone="+92 300 1234567")
        db.session.add_all([species, owner])
        db.session.flush()
        pet = Pet(name="Mano", species_id=species.id, owner_id=owner.id)
        vaccine = VaccineCatalog(name="Rabies Vaccine (Annual)")
        db.session.add_all([pet, vaccine])
        db.session.flush()
        db.session.add(VaccinationReminder(
            pet_id=pet.id, vaccine_id=vaccine.id,
            reminder_date=date.today() - timedelta(days=3), status="Pending"))
        db.session.commit()

    html = auth_client.get("/vaccination/recalls").get_data(as_text=True)
    assert "Mano" in html and "3d overdue" in html
    assert "wa.me/923001234567" in html and "RECALL" in html


def test_sample_tour_no_signup_labelled_demo(client):
    html = client.get("/sample-tour").get_data(as_text=True)
    assert "Sample clinic tour" in html and "Demo data" in html
    assert "Vaccine recall worklist" in html


def test_review_requests_requires_login_and_no_link_state(auth_client):
    html = auth_client.get("/appointments/review-requests").get_data(as_text=True)
    assert "Post-visit Review Requests" in html
    assert "Google Review Link" in html  # honest setup prompt, no invented link


def test_area_page_no_real_clinic_is_noindex(client):
    html = client.get("/vet-clinics/f-7").get_data(as_text=True)
    assert "Vet clinics in F-7" in html
    assert 'content="noindex"' in html  # no real clinic -> never indexed
    assert client.get("/vet-clinics/nowhere").status_code == 404
    sitemap = client.get("/sitemap.xml").get_data(as_text=True)
    assert "/vet-clinics/" not in sitemap  # only areas with real clinics
