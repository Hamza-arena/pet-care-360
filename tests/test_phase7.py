import pytest

from app.extensions import db
from app.models import PlaceType
from tests.test_phase2_geo import add_place, add_type


BOUNDS = {"south": 30, "west": 74, "north": 31, "east": 75}


def viewport(app, **params):
    return app.test_client().get("/api/places/viewport", query_string={**BOUNDS, **params})


@pytest.mark.parametrize("bad", [
    {"west": ""}, {"south": "nan"}, {"north": "inf"}, {"east": 181},
    {"north": 30}, {"west": 76}, {"east": 77}, {"north": 33},
    {"offset": -1}, {"offset": 2**64}, {"limit": 101}, {"type": "unknown"},
])
def test_viewport_validation(app, bad):
    response = viewport(app, **bad)
    assert response.status_code == 400
    assert response.json["error"]["message"]


def test_viewport_boundaries_visibility_and_pagination(app, place_type):
    other = add_type(app, "grooming")
    inactive = add_type(app, "inactive")
    with app.app_context():
        db.session.get(PlaceType, inactive).is_active = False
        db.session.commit()
    a = add_place(app, place_type, "Clinic", 30, 74)
    b = add_place(app, place_type, "Clinic", 31, 75)
    c = add_place(app, other, "Salon", 30.5, 74.2)
    add_place(app, place_type, "Private", 30, 74, is_public=False)
    add_place(app, place_type, "Disabled", 30, 74, is_active=False)
    add_place(app, inactive, "Disabled type", 30, 74)
    add_place(app, place_type, "Outside", 29.999, 74)
    add_place(app, place_type, "Missing", None, None)
    results = viewport(app).json
    assert results["total_count"] == 3
    assert [row["id"] for row in results["results"]] == [a, b, c]
    assert all(row["distance_km"] is None for row in results["results"])
    assert results["results"][0]["clinic_url"] == f"/places/{a}"
    page = viewport(app, type="vet_clinic", limit=1, offset=1).json
    assert page["total_count"] == 2
    assert [row["id"] for row in page["results"]] == [b]
    assert viewport(app, offset=5).json == {"results": [], "total_count": 3}
    assert viewport(app, type="inactive").status_code == 400
