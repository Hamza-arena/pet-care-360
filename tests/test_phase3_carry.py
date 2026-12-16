from app.extensions import db
from app.models import Place, PlaceType


def _place(app, place_type_id, name, **flags):
    with app.app_context():
        value = Place(
            name=name,
            place_type_id=place_type_id,
            latitude=31.5204,
            longitude=74.3587,
            is_active=flags.get("is_active", True),
            is_public=flags.get("is_public", True),
        )
        db.session.add(value)
        db.session.commit()
        return value.id


def test_place_detail_404_for_inactive_private_and_inactive_type(app, place_type):
    inactive_id = _place(app, place_type, "Inactive place", is_active=False)
    private_id = _place(app, place_type, "Private place", is_public=False)
    inactive_type_id = _place(app, place_type, "Inactive type place")
    client = app.test_client()
    assert client.get(f"/places/{inactive_id}").status_code == 404
    assert client.get(f"/places/{private_id}").status_code == 404
    with app.app_context():
        db.session.get(PlaceType, place_type).is_active = False
        db.session.commit()

    assert client.get(f"/places/{inactive_type_id}").status_code == 404


def test_place_types_api_returns_only_active_public_shape(app, place_type):
    with app.app_context():
        db.session.add(PlaceType(key="grooming", label="Grooming", is_active=True))
        db.session.add(PlaceType(key="hidden_type", label="Hidden", is_active=False))
        db.session.commit()

    response = app.test_client().get("/api/place-types")
    assert response.status_code == 200
    assert response.json == {
        "place_types": [
            {"key": "grooming", "label": "Grooming"},
            {"key": "vet_clinic", "label": "Vet Clinic"},
        ]
    }
    assert "is_active" not in response.get_data(as_text=True)


def test_find_care_page_contains_public_map_controls(app):
    response = app.test_client().get("/find-care")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    for text in ("Find care nearby", "Use my location", "Clear", "5 km", "10 km", "20 km", "2D", "3D"):
        assert text in html
    assert "/api/place-types" in html
    assert "/api/places/nearby" in html
    assert "OpenStreetMap" in html
    assert 'data-default-lat="30.3753"' in html
    assert 'data-default-lng="69.3451"' in html


def test_xss_place_name_is_data_not_html_in_api(app, place_type):
    place_id = _place(app, place_type, "<script>alert(1)</script>")
    response = app.test_client().get("/api/places/nearby?lat=31.5204&lng=74.3587&radius_km=5")
    assert response.status_code == 200
    result = next(item for item in response.json["results"] if item["id"] == place_id)
    assert result["name"] == "<script>alert(1)</script>"
