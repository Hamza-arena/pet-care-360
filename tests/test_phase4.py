import re

from app.extensions import db
from app.models import Place, PlaceType
from tests.test_phase1 import csrf_from, login


def add_detail_place(app, place_type_id, **values):
    defaults = {
        "name": "Horse Care Center",
        "place_type_id": place_type_id,
        "latitude": 31.5204,
        "longitude": 74.3587,
        "address": "12 Mall Road",
        "city": "Lahore",
        "phone": "+92 300 1234567",
        "whatsapp": "+92 300 1234567",
        "booking_url": "https://booking.example.test/horse-care",
        "opening_hours": "Mon-Sat 09:00-18:00",
        "bookable": True,
        "is_active": True,
        "is_public": True,
    }
    defaults.update(values)
    with app.app_context():
        place = Place(**defaults)
        db.session.add(place)
        db.session.commit()
        return place.id


def test_place_detail_html_has_label_details_distance_and_actions(app, place_type):
    with app.app_context():
        db.session.get(PlaceType, place_type).label = "Horse Care"
        db.session.commit()
    place_id = add_detail_place(app, place_type)

    response = app.test_client().get(f"/places/{place_id}?lat=31.5200&lng=74.3580")

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    for value in (
        "Horse Care",
        "Horse Care Center",
        "12 Mall Road",
        "Lahore",
        "Mon-Sat 09:00-18:00",
        "km away",
        "Call",
        "WhatsApp",
        "Directions",
        "Book appointment",
        'target="_blank"',
        'rel="noopener"',
    ):
        assert value in html
    assert "https://booking.example.test/horse-care" in html


def test_place_detail_hides_booking_action_without_https_booking_url(app, place_type):
    place_id = add_detail_place(app, place_type, booking_url=None, bookable=False)

    response = app.test_client().get(f"/places/{place_id}")

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Book appointment" not in html


def test_place_detail_escapes_all_user_text(app, place_type):
    malicious = '<script>alert("x")</script>'
    place_id = add_detail_place(
        app,
        place_type,
        name=malicious,
        address=malicious,
        opening_hours=malicious,
    )

    response = app.test_client().get(f"/places/{place_id}")

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "<script>alert(\"x\")</script>" not in html
    assert "&lt;script&gt;" in html


def test_admin_place_type_navigation_create_link_and_label_edit(app, admin, place_type):
    client = app.test_client()
    login(client)

    places_html = client.get("/admin/places/new").get_data(as_text=True)
    assert "Create new place type" in places_html
    assert "/admin/place-types/new" in places_html
    assert "data-default-lat=\"30.3753\"" in places_html
    assert "data-default-lng=\"69.3451\"" in places_html

    types_html = client.get("/admin/place-types").get_data(as_text=True)
    assert "Place types" in types_html
    assert "Edit label" in types_html

    edit_response = client.get(f"/admin/place-types/{place_type}/edit")
    token = csrf_from(edit_response.get_data(as_text=True))
    response = client.post(
        f"/admin/place-types/{place_type}/edit",
        data={"csrf_token": token, "label": "Horse_Care", "submit": "Save label"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Place type label updated." in response.data

    with app.app_context():
        assert db.session.get(PlaceType, place_type).label == "Horse_Care"
    api_response = client.get("/api/place-types")
    assert {item["label"] for item in api_response.json["place_types"]} == {"Horse_Care"}

    existing_id = add_detail_place(app, place_type, latitude=24.8607, longitude=67.0011)
    existing_html = client.get(f"/admin/places/{existing_id}/edit").get_data(as_text=True)
    assert 'data-lat="24.8607"' in existing_html
    assert 'data-lng="67.0011"' in existing_html

    assert 'id="latitude"' in existing_html
    assert 'name="latitude"' in existing_html
    assert 'value="24.8607"' in existing_html
    assert 'name="longitude"' in existing_html
    assert 'value="67.0011"' in existing_html


def test_admin_csrf_tokens_are_hidden_and_never_visible_text(app, admin, place_type):
    client = app.test_client()

    login_html = client.get("/admin/login").get_data(as_text=True)
    login(client)
    admin_pages = [
        login_html,
        client.get("/admin/places/new").get_data(as_text=True),
        client.get("/admin/place-types/new").get_data(as_text=True),
    ]
    place_id = add_detail_place(app, place_type)
    places_html = client.get("/admin/places").get_data(as_text=True)
    admin_pages.append(places_html)
    admin_pages.append(client.get(f"/admin/places/{place_id}/edit").get_data(as_text=True))
    admin_pages.append(client.get(f"/admin/place-types/{place_type}/edit").get_data(as_text=True))

    for html in admin_pages:
        csrf_tags = re.findall(r"<input\b[^>]*name=[\"']csrf_token[\"'][^>]*>", html, flags=re.IGNORECASE)
        assert csrf_tags, "expected a CSRF input on every admin form page"
        for tag in csrf_tags:
            assert re.search(r"\btype=[\"']hidden[\"']", tag, flags=re.IGNORECASE)
            value = re.search(r"\bvalue=[\"']([^\"']+)[\"']", tag, flags=re.IGNORECASE).group(1)
            visible_html = re.sub(r"<input\b[^>]*>", "", html, flags=re.IGNORECASE)
            assert value not in visible_html

    assert f"/admin/places/{place_id}/deactivate" in places_html


def test_create_place_type_returns_to_place_form(app, admin, place_type):
    client = app.test_client()
    login(client)
    response = client.get("/admin/place-types/new")
    token = csrf_from(response.get_data(as_text=True))

    response = client.post(
        "/admin/place-types/new",
        data={
            "csrf_token": token,
            "key": "horse_care",
            "label": "Horse Care",
            "submit": "Create place type",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Register a place" in response.data
    assert b"Horse Care" in response.data


def test_fresh_signout_works_and_stale_csrf_is_friendly(app, admin):
    client = app.test_client()
    login(client)

    stale = client.post("/admin/logout", follow_redirects=True)
    assert stale.status_code == 200
    assert b"This page expired, please try again." in stale.data

    fresh_page = client.get("/admin/places")
    html = fresh_page.get_data(as_text=True)
    token_match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert token_match, "fresh admin page did not render a logout CSRF token"
    signed_out = client.post(
        "/admin/logout",
        data={"csrf_token": token_match.group(1)},
        follow_redirects=True,
    )
    assert signed_out.status_code == 200
    assert b"You have been signed out." in signed_out.data
    assert b"Sign in" in signed_out.data
