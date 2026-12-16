import re

import pytest

from app.extensions import db
from app.models import AdminUser, Place, PlaceType


def csrf_from(html):
    match = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', html)
    assert match, "CSRF token was not rendered"
    return match.group(1)


def login(client, username="admin", password="a-secure-password-123"):
    response = client.get("/admin/login")
    token = csrf_from(response.get_data(as_text=True))
    return client.post(
        "/admin/login",
        data={"username": username, "password": password, "csrf_token": token},
        follow_redirects=True,
    )


def test_health_endpoint_and_empty_state(app):
    client = app.test_client()
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json == {"status": "ok"}

    response = client.get("/admin/places")
    assert response.status_code == 302
    assert "/admin/login" in response.location


def test_coordinate_and_booking_validation(app, place_type):
    with app.app_context():
        invalid_latitude = Place(
            name="Bad latitude",
            place_type_id=place_type,
            latitude=91,
            longitude=70,
        )
        with pytest.raises(ValueError, match="Latitude"):
            invalid_latitude.validate()

        invalid_longitude = Place(
            name="Bad longitude",
            place_type_id=place_type,
            latitude=30,
            longitude=181,
        )
        with pytest.raises(ValueError, match="Longitude"):
            invalid_longitude.validate()

        missing_pair = Place(name="Missing point", place_type_id=place_type, latitude=30)
        with pytest.raises(ValueError, match="provided together"):
            missing_pair.validate()

        invalid_url = Place(
            name="Bad URL", place_type_id=place_type, latitude=30, longitude=70, booking_url="http://example.com"
        )
        with pytest.raises(ValueError, match="HTTPS"):
            invalid_url.validate()

        valid = Place(
            name="Valid place", place_type_id=place_type, latitude=30, longitude=70, booking_url="https://example.com/book"
        )
        assert valid.validate() is valid


def test_admin_cli_creates_hashed_account_and_type(app):
    runner = app.test_cli_runner()
    result = runner.invoke(
        args=["create-admin", "--username", "first-admin", "--password", "a-secure-password-123"]
    )
    assert result.exit_code == 0, result.output
    result = runner.invoke(
        args=["create-place-type", "--key", "grooming", "--label", "Grooming"]
    )
    assert result.exit_code == 0, result.output
    with app.app_context():
        user = AdminUser.query.filter_by(username="first-admin").one()
        assert user.password_hash != "a-secure-password-123"
        assert user.check_password("a-secure-password-123")
        assert PlaceType.query.filter_by(key="grooming").count() == 1


def test_admin_cannot_register_without_csrf(app, admin, place_type):
    client = app.test_client()
    login(client)
    response = client.post(
        "/admin/places/new",
        data={
            "name": "No CSRF Clinic",
            "place_type_id": place_type,
            "latitude": "31.5",
            "longitude": "74.3",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"This page expired, please try again." in response.data
    with app.app_context():
        assert Place.query.filter_by(name="No CSRF Clinic").count() == 0


def test_admin_registers_edits_and_deactivates_place(app, admin, place_type):
    client = app.test_client()
    signed_in = login(client)
    assert signed_in.status_code == 200
    assert b"No places registered yet" in signed_in.data

    response = client.get("/admin/places/new")
    token = csrf_from(response.get_data(as_text=True))
    response = client.post(
        "/admin/places/new",
        data={
            "csrf_token": token,
            "name": "Lahore Pet Clinic",
            "place_type_id": str(place_type),
            "latitude": "31.5204",
            "longitude": "74.3587",
            "address": "Mall Road",
            "city": "Lahore",
            "phone": "03001234567",
            "whatsapp": "03001234567",
            "booking_url": "https://clinic.example/book",
            "opening_hours": "Mon-Sat 09:00-18:00",
            "is_active": "y",
            "is_public": "y",
            "bookable": "y",
            "submit": "Save place",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Place registered successfully" in response.data
    assert b"Lahore Pet Clinic" in response.data

    with app.app_context():
        place = Place.query.filter_by(name="Lahore Pet Clinic").one()
        place_id = place.id
        assert place.latitude == pytest.approx(31.5204)
        assert place.booking_url == "https://clinic.example/book"

    response = client.get(f"/admin/places/{place_id}/edit")
    token = csrf_from(response.get_data(as_text=True))
    response = client.post(
        f"/admin/places/{place_id}/edit",
        data={
            "csrf_token": token,
            "name": "Lahore Pet Clinic Updated",
            "place_type_id": str(place_type),
            "latitude": "31.5205",
            "longitude": "74.3588",
            "is_active": "y",
            "is_public": "y",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Lahore Pet Clinic Updated" in response.data

    with app.app_context():
        assert db.session.get(Place, place_id).name == "Lahore Pet Clinic Updated"

    response = client.get(f"/admin/places/{place_id}/edit")
    token = csrf_from(response.get_data(as_text=True))
    response = client.post(
        f"/admin/places/{place_id}/deactivate",
        data={"csrf_token": token},
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        deactivated = db.session.get(Place, place_id)
        assert deactivated is not None
        assert deactivated.is_active is False
        assert Place.query.filter_by(id=place_id).count() == 1


def test_invalid_booking_url_rejected_by_form(app, admin, place_type):
    client = app.test_client()
    login(client)
    response = client.get("/admin/places/new")
    token = csrf_from(response.get_data(as_text=True))
    response = client.post(
        "/admin/places/new",
        data={
            "csrf_token": token,
            "name": "Unsafe Link Clinic",
            "place_type_id": str(place_type),
            "latitude": "31.5",
            "longitude": "74.3",
            "booking_url": "http://example.com/book",
        },
    )
    assert response.status_code == 200
    assert b"Only HTTPS URLs are accepted" in response.data
    with app.app_context():
        assert Place.query.filter_by(name="Unsafe Link Clinic").count() == 0


def test_login_is_rate_limited_after_repeated_failures(app, admin):
    client = app.test_client()
    response = client.get("/admin/login")
    token = csrf_from(response.get_data(as_text=True))
    for _ in range(3):
        response = client.post(
            "/admin/login",
            data={"username": "admin", "password": "wrong-password", "csrf_token": token},
        )
    assert response.status_code == 200
    response = client.get("/admin/login")
    token = csrf_from(response.get_data(as_text=True))
    response = client.post(
        "/admin/login",
        data={"username": "admin", "password": "a-secure-password-123", "csrf_token": token},
    )
    assert response.status_code == 429
