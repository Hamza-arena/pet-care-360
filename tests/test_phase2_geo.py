from math import degrees

import pytest

from app.extensions import db
from app.models import Place, PlaceType
from app.services.places import EARTH_RADIUS_KM, haversine_km


def add_type(app, key, label=None):
    with app.app_context():
        value = PlaceType(key=key, label=label or key.replace("_", " ").title())
        db.session.add(value)
        db.session.commit()
        return value.id


def add_place(app, place_type_id, name, latitude, longitude, **kwargs):
    with app.app_context():
        place = Place(
            name=name,
            place_type_id=place_type_id,
            latitude=latitude,
            longitude=longitude,
            is_active=kwargs.pop("is_active", True),
            is_public=kwargs.pop("is_public", True),
            bookable=kwargs.pop("bookable", False),
            address=kwargs.pop("address", "Test address"),
            phone=kwargs.pop("phone", "03001234567"),
            booking_url=kwargs.pop("booking_url", "https://example.com/book"),
            **kwargs,
        )
        db.session.add(place)
        db.session.commit()
        return place.id


def nearby(client, **params):
    return client.get("/api/places/nearby", query_string=params)


def test_haversine_known_values_and_symmetry():
    assert haversine_km(31.5204, 74.3587, 31.5204, 74.3587) == pytest.approx(0)
    one_degree_latitude = haversine_km(0, 0, 1, 0)
    assert one_degree_latitude == pytest.approx(111.195, rel=0.001)
    assert haversine_km(1, 2, 3, 4) == pytest.approx(haversine_km(3, 4, 1, 2))
    assert haversine_km(0, 0, 0, 180) == pytest.approx(3.141592653589793 * EARTH_RADIUS_KM, rel=1e-9)


def test_boundary_includes_5_0_km_and_excludes_5_01_km(app, place_type):
    exact_id = add_place(app, place_type, "Exactly five", degrees(5.0 / EARTH_RADIUS_KM), 0)
    outside_id = add_place(app, place_type, "Just outside", degrees(5.01 / EARTH_RADIUS_KM), 0)
    response = nearby(app.test_client(), lat=0, lng=0, radius_km=5)
    assert response.status_code == 200
    ids = [item["id"] for item in response.json["results"]]
    assert exact_id in ids
    assert outside_id not in ids


def test_nearby_orders_by_distance_and_supports_pagination(app, place_type):
    far_id = add_place(app, place_type, "Far", 0.02, 0)
    near_id = add_place(app, place_type, "Near", 0.005, 0)
    middle_id = add_place(app, place_type, "Middle", 0.01, 0)
    response = nearby(app.test_client(), lat=0, lng=0, radius_km=5, limit=2)
    assert response.status_code == 200
    assert response.json["total_count"] == 3
    assert [item["id"] for item in response.json["results"]] == [near_id, middle_id]
    response = nearby(app.test_client(), lat=0, lng=0, radius_km=5, limit=2, offset=2)
    assert [item["id"] for item in response.json["results"]] == [far_id]


def test_type_filter_and_visibility_rules(app, place_type):
    grooming_id = add_type(app, "grooming", "Grooming")
    clinic_id = add_place(app, place_type, "Visible clinic", 0.005, 0)
    add_place(app, grooming_id, "Visible grooming", 0.006, 0)
    add_place(app, place_type, "Inactive clinic", 0.004, 0, is_active=False)
    add_place(app, place_type, "Private clinic", 0.003, 0, is_public=False)
    response = nearby(app.test_client(), lat=0, lng=0, radius_km=5, type="vet_clinic")
    assert response.status_code == 200
    assert [item["id"] for item in response.json["results"]] == [clinic_id]
    assert response.json["results"][0]["type"] == "vet_clinic"
    assert response.json["results"][0]["type_label"] == "Vet Clinic"


def test_empty_result_and_response_has_no_unrequested_private_fields(app, place_type):
    place_id = add_place(
        app,
        place_type,
        "Visible clinic",
        31.5204,
        74.3587,
        address="Public address",
        phone="03001234567",
        whatsapp="03009999999",
        booking_url="https://example.com/private-booking",
        bookable=True,
    )
    response = nearby(app.test_client(), lat=0, lng=0, radius_km=5)
    assert response.status_code == 200
    assert response.json == {"results": [], "total_count": 0}

    response = nearby(app.test_client(), lat=31.5204, lng=74.3587, radius_km=5)
    assert response.status_code == 200
    result = response.json["results"][0]
    assert result["id"] == place_id
    assert set(result) == {
        "id",
        "name",
        "type",
        "lat",
        "lng",
        "distance_km",
        "address",
        "phone",
        "bookable",
        "clinic_url",
        "type_label",
    }
    assert "whatsapp" not in result
    assert "booking_url" not in result
    assert result["clinic_url"].startswith(f"/places/{place_id}")


@pytest.mark.parametrize(
    "query",
    [
        {"lng": 0, "radius_km": 5},
        {"lat": 0, "radius_km": 5},
        {"lat": 91, "lng": 0, "radius_km": 5},
        {"lat": 0, "lng": 181, "radius_km": 5},
        {"lat": "not-a-number", "lng": 0, "radius_km": 5},
        {"lat": 0, "lng": 0, "radius_km": 7},
        {"lat": 0, "lng": 0, "radius_km": 25},
        {"lat": 0, "lng": 0, "radius_km": "not-a-radius"},
        {"lat": 0, "lng": 0, "radius_km": 5, "type": "missing_type"},
        {"lat": 0, "lng": 0, "radius_km": 5, "limit": 0},
        {"lat": 0, "lng": 0, "radius_km": 5, "offset": -1},
    ],
)
def test_invalid_nearby_parameters_return_4xx(app, query):
    response = nearby(app.test_client(), **query)
    assert 400 <= response.status_code < 500
    assert response.is_json
    assert set(response.json["error"]) == {"code", "message"}


def test_query_handles_many_fixture_rows(app, place_type):
    with app.app_context():
        db.session.bulk_save_objects(
            [
                Place(
                    name=f"Fixture {index}",
                    place_type_id=place_type,
                    latitude=(index % 20) * 0.001,
                    longitude=(index % 20) * 0.001,
                    is_active=True,
                    is_public=True,
                )
                for index in range(1000)
            ]
        )
        db.session.commit()
    response = nearby(app.test_client(), lat=0, lng=0, radius_km=5)
    assert response.status_code == 200
    assert response.json["total_count"] == 1000
    assert len(response.json["results"]) == 100
