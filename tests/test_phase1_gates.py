from datetime import datetime, timezone

import pytest
from sqlalchemy import DateTime, bindparam, inspect, text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Place, PlaceType
from tests.test_phase1 import csrf_from, login


ADMIN_GET_ROUTES = [
    "/admin/places",
    "/admin/place-types/new",
    "/admin/places/new",
    "/admin/places/999/edit",
]


def _csrf(client):
    response = client.get("/admin/login")
    if response.status_code == 200:
        return csrf_from(response.get_data(as_text=True))
    return csrf_from(client.get("/admin/places/new").get_data(as_text=True))


def _seed_place(app, place_type_id):
    with app.app_context():
        place = Place(
            name="Gate Test Clinic",
            place_type_id=place_type_id,
            latitude=31.5204,
            longitude=74.3587,
            is_active=True,
            is_public=True,
        )
        db.session.add(place)
        db.session.commit()
        return place.id


@pytest.mark.parametrize("route", ADMIN_GET_ROUTES)
def test_every_admin_get_route_requires_authentication(app, route):
    response = app.test_client().get(route)
    assert response.status_code == 302
    assert "/admin/login" in response.location


@pytest.mark.parametrize(
    ("route", "method"),
    [
        ("/admin/place-types/new", "GET"),
        ("/admin/places/new", "GET"),
        ("/admin/places/999/edit", "GET"),
        ("/admin/places/new", "POST"),
        ("/admin/places/999/deactivate", "POST"),
        ("/admin/logout", "POST"),
    ],
)
def test_every_protected_admin_route_requires_authentication(app, route, method):
    client = app.test_client()
    token = _csrf(client)
    response = client.open(route, method=method, data={"csrf_token": token})
    assert response.status_code == 302
    assert "/admin/login" in response.location


def test_csrf_rejection_on_every_post_route(app, admin, place_type):
    place_id = _seed_place(app, place_type)
    client = app.test_client()

    post_routes = [
        ("/admin/login", {"username": "admin", "password": "a-secure-password-123"}),
        ("/admin/place-types/new", {"key": "store", "label": "Pet Store"}),
        (
            "/admin/places/new",
            {"name": "CSRF Place", "place_type_id": str(place_type), "latitude": "31", "longitude": "74"},
        ),
        (
            f"/admin/places/{place_id}/edit",
            {"name": "CSRF Edit", "place_type_id": str(place_type), "latitude": "31", "longitude": "74"},
        ),
    ]

    for route, data in post_routes:
        response = client.post(route, data=data, follow_redirects=True)
        assert response.status_code == 200, route
        assert b"This page expired, please try again." in response.data, route

    login(client)
    for route, data in [
        ("/admin/logout", {}),
        (f"/admin/places/{place_id}/deactivate", {}),
    ]:
        response = client.post(route, data=data, follow_redirects=True)
        assert response.status_code == 200, route
        assert b"This page expired, please try again." in response.data, route


@pytest.mark.parametrize("booking_url", ["http://example.com/book", "javascript:alert(1)"])
def test_form_rejects_non_https_booking_urls(app, admin, place_type, booking_url):
    client = app.test_client()
    login(client)
    token = _csrf(client)
    response = client.post(
        "/admin/places/new",
        data={
            "csrf_token": token,
            "name": "Unsafe URL Place",
            "place_type_id": str(place_type),
            "latitude": "31.5",
            "longitude": "74.3",
            "booking_url": booking_url,
        },
    )
    assert response.status_code == 200
    assert b"Only HTTPS URLs are accepted" in response.data or b"complete HTTPS URL" in response.data
    with app.app_context():
        assert Place.query.filter_by(name="Unsafe URL Place").count() == 0


def test_database_check_constraints_and_indexes(app, place_type):
    now = datetime.now(timezone.utc)
    with app.app_context():
        for latitude, longitude in [(91, 70), (30, 181)]:
            with pytest.raises(IntegrityError):
                db.session.execute(
                    text(
                        "INSERT INTO places "
                        "(name, place_type_id, latitude, longitude, is_active, is_public, bookable, created_at, updated_at) "
                        "VALUES (:name, :place_type_id, :latitude, :longitude, :is_active, :is_public, :bookable, :created_at, :updated_at)"
                    ).bindparams(
                        bindparam("created_at", type_=DateTime(timezone=True)),
                        bindparam("updated_at", type_=DateTime(timezone=True)),
                    ),
                    {
                        "name": "DB constraint probe",
                        "place_type_id": place_type,
                        "latitude": latitude,
                        "longitude": longitude,
                        "is_active": True,
                        "is_public": True,
                        "bookable": False,
                        "created_at": now,
                        "updated_at": now,
                    },
                )
                db.session.commit()
            db.session.rollback()

        inspector = inspect(db.engine)
        index_names = {item["name"] for item in inspector.get_indexes("places")}
        assert {
            "ix_places_coordinates",
            "ix_places_visibility",
            "ix_places_place_type_id",
            "ix_places_is_active",
            "ix_places_is_public",
        }.issubset(index_names)
        check_names = {item["name"] for item in inspector.get_check_constraints("places")}
        assert {"ck_places_latitude_range", "ck_places_longitude_range"}.issubset(check_names)
