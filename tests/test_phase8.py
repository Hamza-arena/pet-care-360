import pytest
from sqlalchemy import text

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import (
    Business, Category, Offering, Place, PlaceType, Service, Species,
)
from tests.test_phase1 import csrf_from, login
from tests.test_phase2_geo import add_place


def catalog():
    parent = Category(key="health", label="Health")
    vet = PlaceType(key="vet", label="Vet", category=parent)
    groom = Service(key="groom", label="Grooming")
    exam = Service(key="exam", label="Checkup")
    cat = Species(key="cat", label="Cats")
    dog = Species(key="dog", label="Dogs")
    main = Place(
        name="Central", place_type=vet, latitude=31.51, longitude=74.31,
        business=Business(name="City Vets"), opening_hours="9 to 5",
        offerings=[
            Offering(service=groom, species=dog), Offering(service=exam, species=cat),
            Offering(service=exam, species=dog),
        ],
    )
    db.session.add(main)
    db.session.commit()
    return main


@pytest.mark.parametrize("url,params", [
    ("/api/places/nearby", dict(lat=31.51, lng=74.31, radius_km=5)),
    ("/api/places/viewport", dict(west=74, east=75, south=31, north=32)),
])
def test_service_species_pairs_and_hidden_category(app, url, params):
    with app.app_context():
        branch = catalog()
        branch_id = branch.id
    client = app.test_client()

    def search(**filters):
        return client.get(url, query_string={**params, **filters})

    assert search(category="health", species="dog", service=["exam", "groom"]).json["total_count"] == 1
    assert search(species="cat", service=["exam", "groom"]).json["total_count"] == 0
    assert search(species="cat").json["total_count"] == 1
    assert search(service="exam").json["total_count"] == 1
    assert search(service="unknown").status_code == 400
    assert search(species="unknown").status_code == 400
    with app.app_context():
        Category.query.one().is_active = False
        db.session.commit()
    assert search().json["total_count"] == 0
    assert search(category="health").status_code == 400
    assert search(type="vet").status_code == 400
    assert client.get("/api/place-types").json["place_types"] == []
    assert client.get(f"/places/{branch_id}").status_code == 404


def test_public_branch_profile_and_private_siblings(app):
    with app.app_context():
        branch = catalog()
        for name, public in [("North", True), ("Hidden office", False)]:
            db.session.add(Place(name=name, business=branch.business, place_type=branch.place_type,
                                 is_public=public, phone="1234567"))
        db.session.commit()
        path = f"/places/{branch.id}"
        sibling = f"/places/{Place.query.filter_by(name='North').one().id}"
    client = app.test_client()
    html = client.get(path).text
    for label in ("City Vets", "Grooming", "Checkup", "Cats", "Dogs", "9 to 5", sibling):
        assert label in html
    assert "Hidden office" not in html
    assert "Directions" not in client.get(sibling).text


def test_admin_link_offerings_and_review(app, admin):
    with app.app_context():
        main = catalog()
        business_id = main.business.id
        place_type_id = main.place_type_id
        pair = f"{Service.query.filter_by(key='exam').one().id}:{Species.query.filter_by(key='cat').one().id}"
        first = main.id
    client = app.test_client()
    assert client.get("/admin/directory").status_code == 302
    login(client)
    token = csrf_from(client.get("/admin/places/new").text)
    data = dict(csrf_token=token, name="Second", place_type_id=place_type_id, business_id=business_id,
                latitude="31.51", longitude="74.31", phone="03001234567", offerings=[pair],
                opening_hours="Evenings", is_active="y", is_public="y")
    assert client.post("/admin/places/new", data=data).status_code == 302
    with app.app_context():
        second = Place.query.filter_by(name="Second").one()
        assert len(second.business.branches) == 2
        assert second.offerings[0].species.key == "cat"
        second_id = second.id
    path = f"/admin/places/{second_id}/edit"
    assert f'value="{pair}" checked' in client.get(path).text
    assert "Nearby pins match" in client.get("/admin/directory").text
    assert client.post(f"/admin/directory/distinct/{first}/{second_id}", data={"csrf_token": token}).status_code == 302
    assert "Nearby pins match" not in client.get("/admin/directory").text
    assert client.post(path, data={**data, "offerings": ["999:888"]}).status_code == 200
    data.pop("business_id")
    data.pop("offerings")
    data.update(name="New name", phone="03001234568")
    assert client.post(path, data=data).status_code == 302
    with app.app_context():
        second = db.session.get(Place, second_id)
        assert second.business.id == business_id
        assert second.phone == "03001234568"
        assert len(second.offerings) == 1
        assert db.session.get(Place, first).opening_hours == "9 to 5"
    assert client.post(path, data={**data, "offerings_present": "1"}).status_code == 302
    with app.app_context():
        assert db.session.get(Place, second_id).offerings == []


def test_backfill_counts_and_repeated_run(app, place_type):
    for _ in range(2):
        add_place(app, place_type, "Same name", None, None)
    runner = app.test_cli_runner()
    for expected in (2, 0):
        result = runner.invoke(args=["backfill-businesses"])
        assert result.exit_code == 0, result.exception
        assert f"places=2 linked=2 created={expected}" in result.output
    with app.app_context():
        assert Business.query.count() == 2


def test_admin_directory_and_transfer(app, admin, place_type):
    client = app.test_client()
    login(client)
    token = csrf_from(client.get("/admin/directory").text)

    def post(path, **values):
        return client.post("/admin/" + path, data=dict(csrf_token=token, **values))

    for kind, key in (("category", "health"), ("service", "checkup"), ("species", "cat")):
        data = dict(kind=kind, key=key, label=key.title())
        assert post("directory", **data).status_code == 302
        assert "already exists" in post("directory", **data).text
    with app.app_context():
        parent = Category.query.one().id
    assert post(f"place-types/{place_type}/edit", category_id=parent, label="Vet").status_code == 302
    assert "Health / Vet" in client.get("/admin/place-types").text
    ids = [add_place(app, place_type, "Same", 31.5, 74.3) for _ in range(2)]
    assert app.test_cli_runner().invoke(args=["backfill-businesses"]).exit_code == 0
    with app.app_context():
        target = db.session.get(Place, ids[0]).business.id
    assert post(f"businesses/{target}/edit", name="Network").status_code == 302
    response = post(f"places/{ids[1]}/edit", place_type_id=place_type, business_id=target,
                    name="West", latitude=31.5, longitude=74.3, is_active="y", is_public="y")
    assert response.status_code == 302
    assert "Other locations of Network" in client.get(f"/places/{ids[1]}").text
    with app.app_context():
        assert len(db.session.get(Business, target).branches) == 2
    for action, code in [("hide", 404), ("show", 200)]:
        assert post(f"categories/{parent}/visibility", visibility=action).status_code == 302
        assert client.get(f"/places/{ids[0]}").status_code == code


def test_upgrade_from_legacy_and_rollback():
    class Local(Config):
        APP_ENV = "testing"
        TESTING = True
        SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"

    app = create_app(Local)
    runner = app.test_cli_runner()

    def migrate(*args):
        result = runner.invoke(args=["db", *args])
        assert result.exit_code == 0, (result.output, result.exception)

    migrate("upgrade", "0003_remove_redundant_indexes")
    with app.app_context():
        kind = PlaceType(key="old", label="Old type")
        db.session.add_all([
            Place(id=31, name="Same", place_type=kind, phone="0123", opening_hours="Weekends"),
            Place(id=49, name="Same", place_type=kind, latitude=31.5, longitude=74.3,
                  is_public=False, booking_url="https://example.org/book"),
        ])
        db.session.commit()

    def snapshot():
        with app.app_context():
            return db.session.execute(text("SELECT * FROM places ORDER BY id")).all()

    original = snapshot()
    for _ in range(2):
        migrate("upgrade")
        assert snapshot() == original
        with app.app_context():
            assert Business.query.count() == 2
            assert len({p.business.id for p in Place.query}) == 2
        migrate("downgrade", "0003_remove_redundant_indexes")
        assert snapshot() == original
