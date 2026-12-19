"""Round 3: owner due banner, health card, no-show, claim inbox, Urdu."""
from datetime import date, timedelta


def test_health_card_bad_token_404(client):
    assert client.get("/pets/health-card/not-a-token").status_code == 404


def test_health_card_share_link_roundtrip(auth_client, app):
    from app.extensions import db
    from app.models import Owner, Pet, Species

    with app.app_context():
        species = Species(name="Dog")
        owner = Owner(first_name="Card", last_name="Owner",
                      phone="+92 300 9999999")
        db.session.add_all([species, owner])
        db.session.flush()
        pet = Pet(name="Sheru", species_id=species.id, owner_id=owner.id)
        db.session.add(pet)
        db.session.commit()
        pet_id = pet.id

    resp = auth_client.get(f"/pets/{pet_id}/health-card-link",
                           follow_redirects=True)
    html = resp.get_data(as_text=True)
    assert "health-card/" in html
    import re
    token = re.search(r"health-card/([A-Za-z0-9_\-\.]+)", html).group(1)
    card = auth_client.get(f"/pets/health-card/{token}").get_data(as_text=True)
    assert "Sheru" in card and "Health Card" in card
    assert "9999999" not in card  # owner phone never on public card


def test_no_show_followups_login_and_empty(auth_client, app):
    fresh = app.test_client()
    assert fresh.get("/appointments/no-show-followups").status_code in (302, 401)
    html = auth_client.get("/appointments/no-show-followups").get_data(as_text=True)
    assert "No-Show Follow-ups" in html


def test_claim_inbox_lists_and_marks_handled(auth_client, app):
    from app.extensions import db
    from app.models.audit import AuditLog, log_activity

    with app.app_context():
        log_activity('CLAIM_REQUEST', 'Clinic', None,
                     'Claim request: Test Clinic (Lahore) by Ali '
                     'WhatsApp 03001234567 category=both')
        db.session.commit()
        claim_id = AuditLog.query.filter_by(
            action='CLAIM_REQUEST').order_by(AuditLog.id.desc()).first().id

    html = auth_client.get("/admin/claim-requests").get_data(as_text=True)
    assert "Test Clinic" in html and "Pending" in html
    auth_client.post(f"/admin/claim-requests/{claim_id}/handled")
    html = auth_client.get("/admin/claim-requests").get_data(as_text=True)
    assert "Handled" in html


def test_urdu_toggle_present_on_home(client):
    html = client.get("/").get_data(as_text=True)
    assert "urduToggle" in html and "data-i18n-ur" in html
