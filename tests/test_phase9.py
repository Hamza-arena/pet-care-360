from time import time

from werkzeug.security import check_password_hash

from app.extensions import db
from app.models import Favorite, OwnerSession, PetOwner, PetProfile, Place
from tests.test_phase1 import csrf_from, login
from tests.test_phase2_geo import add_place


PASSWORD = "local-fixture-password"


def access(client, name="paws", action="register", password=PASSWORD, suffix=""):
    url = f"/account/{action}{suffix}"
    token = csrf_from(client.get(url).text)
    return client.post(url, data=dict(
        username=name, password=password, confirm=password, csrf_token=token,
        role="admin", business_id=1,
    ))


def owner_client(app, name="paws"):
    client = app.test_client()
    assert access(client, name).location == "/account"
    return client


def submit(client, url, **data):
    token = csrf_from(client.get("/account").text)
    return client.post("/account/" + url, data=dict(csrf_token=token, **data))


def test_guest_and_admin_boundaries(app, admin):
    guest = app.test_client()
    assert guest.get("/find-care").status_code == 200
    assert guest.get("/account").location == "/account/login"
    assert guest.get("/account/pets/new").location == "/account/login"
    assert guest.post("/account/register", data={"username": "bad"}).status_code == 302
    with app.app_context():
        assert PetOwner.query.count() == 0
    owner = owner_client(app, "admin")
    assert owner.get("/admin/places").location.startswith("/admin/login")
    assert owner.get("/admin/directory").location.startswith("/admin/login")
    assert login(owner).status_code == 200
    assert owner.get("/account").location == "/admin/places"
    assert owner.get("/account/register").location == "/admin/places"
    assert owner.get("/admin/places").status_code == 200
    with app.app_context():
        assert OwnerSession.query.count() == 0


def test_password_validation_duplicate_and_login_throttle(app):
    other = app.test_client()
    assert access(other, password="tiny").status_code == 200
    owner_client(app, "Fluffy")
    assert "unavailable" in access(other, name="FLUFFY").text
    with app.app_context():
        account = PetOwner.query.one()
        assert account.username == "fluffy"
        assert account.password_hash != PASSWORD and check_password_hash(account.password_hash, PASSWORD)
    for _ in range(app.config["LOGIN_MAX_FAILURES"]):
        assert "Invalid username" in access(other, "fluffy", "login", "incorrect").text
    assert access(other, "fluffy", "login").status_code == 429


def test_logout_expiry_disabled_account_and_return_destination(app):
    client = owner_client(app)
    original = client.get_cookie("session").value
    assert submit(client, "logout").location == "/find-care"
    client.set_cookie("session", original)
    assert client.get("/account").location == "/account/login"
    assert access(client, action="login", suffix="?next=https://example.org").location == "/account"
    with app.app_context():
        OwnerSession.query.one().expires_at = int(time()) - 1
        db.session.commit()
    assert client.get("/account").location == "/account/login"
    assert access(client, action="login", suffix="?place=7").location == "/places/7"
    with app.app_context():
        PetOwner.query.one().is_active = False
        db.session.commit()
    assert client.get("/account").location == "/account/login"


def test_pet_isolation_and_scoped_changes(app):
    first = owner_client(app, "first")
    second = owner_client(app, "second")
    data = dict(name="Milo", animal="Cats", breed="Persian", owner_id=2)
    assert submit(first, "pets/new", **data).status_code == 302
    with app.app_context():
        pet = PetProfile.query.one()
        assert pet.owner_id == PetOwner.query.filter_by(username="first").one().id
        path = f"pets/{pet.id}"
    assert first.get("/account").cache_control.no_store
    assert "Milo" not in second.get("/account").text
    assert second.get("/account/" + path + "/edit").status_code == 404
    for action in ("edit", "delete"):
        assert submit(second, path + "/" + action, **data).status_code == 404
    assert "Milo" in first.get("/account").text
    assert submit(first, path + "/edit", name="Ruby", animal="Dog").status_code == 302
    assert "Ruby" in first.get("/account").text
    assert first.post("/account/" + path + "/delete").status_code == 302
    assert "Ruby" in first.get("/account").text
    assert submit(first, path + "/delete").status_code == 302
    assert "Ruby" not in first.get("/account").text


def test_saved_branch_visibility_duplicates_and_ownership(app, place_type):
    place_id = add_place(app, place_type, "Private later", 31, 74)
    path = f"favorites/{place_id}"
    first = owner_client(app)
    second = owner_client(app, "others")
    for _ in range(2):
        assert submit(first, path, action="save").status_code == 302
    with app.app_context():
        assert Favorite.query.count() == 1
    assert "Private later" not in second.get("/account").text
    submit(second, path, action="remove")
    assert "Private later" in first.get("/account").text
    assert "Remove from saved" in first.get(f"/places/{place_id}").text
    assert "Save place" in second.get(f"/places/{place_id}").text
    submit(second, path, action="save")
    with app.app_context():
        db.session.get(Place, place_id).is_public = False
        db.session.commit()
    html = first.get("/account").text
    assert "Private later" not in html and "1 unavailable" in html
    assert submit(first, path, action="save").status_code == 404
    submit(first, "favorites/clear-unavailable")
    assert "1 unavailable" not in first.get("/account").text
    assert "1 unavailable" in second.get("/account").text


def test_preferences_are_private_and_validate_radius(app):
    first = owner_client(app)
    assert submit(first, "preferences", radius_km=30).status_code == 400
    assert submit(first, "preferences", radius_km=10, list_view="y", lat=31, lng=74).status_code == 302
    page = first.get("/find-care")
    assert 'data-radius-default="10"' in page.text and 'data-view-default="list"' in page.text
    assert page.cache_control.no_store
    assert 'data-radius-default="5"' in app.test_client().get("/find-care").text
    with app.app_context():
        assert not {"lat", "lng", "latitude", "longitude"}.intersection(PetOwner.__table__.columns.keys())
        assert PetOwner.query.one().radius_km == 10
