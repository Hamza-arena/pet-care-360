from io import BytesIO

from PIL import Image
import pytest

from app.extensions import db
from app.models import (
    BranchAvailability, NoticeAlert, NoticeMessage, PetNotice, Service, Species,
)
from app.services.discovery import interpret
from tests.test_phase1 import csrf_from, login
from tests.test_phase2_geo import add_place
from tests.test_phase9 import owner_client
from tests.test_phase10 import post


@pytest.fixture
def catalog(app):
    with app.app_context():
        db.session.add_all([Species(key="cat", label="Cats"), Species(key="dog", label="Dogs"),
                            Service(key="exam", label="Consultation"), Service(key="grooming", label="Grooming")])
        db.session.commit()


def test_phrase_evaluation(app, catalog):
    client = app.test_client()
    token = csrf_from(client.get("/find-care").text)
    assert client.post("/api/interpret", data={"query": "billi"}).status_code == 400
    for phrase, animal, service, area in [
        ("Cat consultation in Lahore", "cat", "exam", "Lahore"),
        ("بِلّی کا معائنہ لاہور", "cat", "exam", "Lahore"),
        ("Billi ka muaina Lahor", "cat", "exam", "Lahore"),
        ("dog grooming in Johar Town, Lahore", "dog", "grooming", "Johar Town, Lahore"),
        ("کتے کی گرومنگ جوہر ٹاؤن لاہور", "dog", "grooming", "Johar Town, Lahore"),
        ("kutta baal katwana johar town", "dog", "grooming", "Johar Town, Lahore"),
    ]:
        result = client.post("/api/interpret", data={"query": phrase, "csrf_token": token})
        assert result.cache_control.no_store
        assert result.json == dict(animal=animal, services=[service], area=area, ambiguous=[], unsupported=False)
    with app.app_context():
        result = interpret("cat dog Lahore Karachi")
        assert result["ambiguous"] == ["animal", "area"] and not result["animal"] and not result["area"]
        assert interpret("catapult treatment")["unsupported"]
        assert interpret("billi vaccine")["services"] == []
        assert interpret("exam and grooming")["services"] == ["exam", "grooming"]
        assert interpret("DHA")["unsupported"]


def test_adapter_cannot_invent_answers(app, catalog):
    with app.app_context():
        app.config["SEARCH_FILTER_ADAPTER"] = lambda _: {"animal": "cat"}
        assert interpret("unknown")["unsupported"]
        app.config["SEARCH_AI_ENABLED"] = True
        assert interpret("unknown")["animal"] == "cat"
        for bad in [{"services": ["nonexistent"]}, {"area": "Exact address"}, {"animal": "cat", "advice": "x"},
                    {"open": True}, {"business": "Ghost"}, "text", {"animal": ["dog"]}]:
            app.config["SEARCH_FILTER_ADAPTER"] = lambda _: bad
            assert interpret("unknown")["unsupported"]
        assert interpret("dog cat")["ambiguous"] == ["animal"]


def test_ranking_before_pagination_no_emergency_inference(app, place_type):
    ids = [add_place(app, place_type, str(i), 31 + delta, 74, is_public=i != 4)
           for i, delta in enumerate([0, .01, .02, .02, 0])]
    with app.app_context():
        for i in (0, 2, 3, 4):
            db.session.add(BranchAvailability(
                place_id=ids[i], zone="Asia/Karachi", weekly={str(d): [[0, 1440]] if i else [] for d in range(7)},
                special={}, emergency_capable=True, accepting=True, animals=["cat"],
                source="staff", confirmed_at=1, expires_at=2))
        db.session.commit()
    client = app.test_client()
    url = "/api/places/nearby?lat=31&lng=74&radius_km=5"
    assert [v["id"] for v in client.get(url).json["results"]] == ids[:4]
    response = client.get(url + "&sort=hours")
    assert response.cache_control.no_store
    assert [v["id"] for v in response.json["results"]] == [ids[2], ids[3], ids[1], ids[0]]
    assert client.get(url + "&sort=hours&offset=1&limit=1").json["results"][0]["id"] == ids[3]
    assert client.get(url + "&sort=paid").status_code == 400


BOARD = "/lost-found"
FIELDS = dict(kind="Lost", animal="Cat", color="Ginger", area="Lahore")


def picture():
    stream = BytesIO()
    Image.new("RGB", (800, 100)).save(stream, "JPEG", comment=b"private-location")
    stream.seek(0)
    return stream, "private.jpg"


def test_board_switch_and_upload_limits(app):
    client = owner_client(app)
    assert client.get(BOARD).status_code == 404
    assert post(client, BOARD + "/new", **FIELDS).status_code == 404
    app.config["LOST_FOUND_ENABLED"] = True
    assert client.post(BOARD + "/new", data=FIELDS).status_code == 400
    assert post(client, BOARD + "/new", **{**FIELDS, "area": "Street 12"}).status_code == 400
    assert post(client, BOARD + "/new", **FIELDS, photo=picture()).status_code == 400
    assert post(client, BOARD + "/new", **FIELDS, photo=(BytesIO(b"bad"), "a.jpg"), consent="yes").status_code == 400
    assert post(client, BOARD + "/new", **FIELDS, photo=(BytesIO(b"x"*2000001), "a.png"), consent="yes").status_code == 413
    assert post(client, BOARD + "/new", **FIELDS, photo=picture(), consent="yes").status_code == 302
    with app.app_context():
        path = BOARD + "/" + PetNotice.query.one().id
    assert post(client, path + "/manage", action="remove-photo").status_code == 302
    assert client.get(path + "/photo").status_code == 404
    with app.app_context():
        PetNotice.query.one().expires_at = 0
        db.session.commit()
    assert post(client, path + "/manage", action="resolve").status_code == 404
    result = app.test_cli_runner().invoke(args=["purge-notices"])
    assert result.exit_code == 0 and "Deleted 1" in result.output


def test_transparent_pixels_are_not_published(app):
    app.config["LOST_FOUND_ENABLED"] = True
    client = owner_client(app)
    stream = BytesIO()
    Image.new("RGBA", (20, 20), (255, 0, 0, 0)).save(stream, "PNG")
    stream.seek(0)
    assert post(client, BOARD + "/new", **FIELDS, photo=(stream, "hidden.png"), consent="yes").status_code == 302
    with app.app_context():
        image = Image.open(BytesIO(PetNotice.query.one().photo))
        assert image.getpixel((0, 0)) == (255, 255, 255) and not image.getexif()


def test_moderation_alerts_private_contact_and_resolution(app, admin):
    app.config["LOST_FOUND_ENABLED"] = True
    author, finder, other = [owner_client(app, name) for name in ("secret_owner", "secret_finder", "third")]
    guest, mod = app.test_client(), app.test_client()
    login(mod)
    assert post(finder, BOARD + "/alerts", area="Lahore", action="subscribe").status_code == 302
    post(other, BOARD + "/alerts", area="Karachi", action="subscribe")
    assert post(author, BOARD + "/new", **FIELDS, photo=picture(), consent="yes").status_code == 302
    with app.app_context():
        path = BOARD + "/" + PetNotice.query.one().id
        assert not NoticeAlert.query.count()

    token = csrf_from(mod.get(BOARD).text)

    def review():
        return mod.post(path + "/review", data=dict(action="approve", csrf_token=token))

    assert guest.get(path + "/photo").status_code == 404
    assert "Ginger" not in guest.get(BOARD).text
    assert post(finder, path + "/review", action="approve").location.startswith("/admin/login")
    assert review().status_code == 302
    photo = guest.get(path + "/photo")
    assert photo.cache_control.no_store and photo.mimetype == "image/jpeg"
    assert b"private-location" not in photo.data and Image.open(BytesIO(photo.data)).width == 720
    assert "Ginger Cat" in finder.get(BOARD + "?view=alerts").text
    assert "Ginger Cat" not in other.get(BOARD + "?view=alerts").text
    assert post(other, path + "/manage", action="resolve").status_code == 404
    assert post(finder, path + "/message", body="secret sighting", recipient_id=3).status_code == 302
    with app.app_context():
        reply = NoticeMessage.query.one().id
    assert post(author, path + "/message", body="private reply", reply=reply).status_code == 302
    assert "private reply" in finder.get(BOARD + "?view=inbox").text
    assert "secret sighting" in author.get(BOARD + "?view=inbox").text
    for visitor in (other, guest, mod):
        html = visitor.get(BOARD + "?view=public").text
        assert "Ginger" in html and "secret_" not in html and "private reply" not in html and "secret sighting" not in html
    assert post(other, path + "/flag", reason="Unsafe photo").status_code == 302
    assert guest.get(path + "/photo").status_code == 404
    assert "Unsafe photo" in mod.get(BOARD).text
    assert review().status_code == 302
    with app.app_context():
        assert NoticeAlert.query.count() == 1
    assert post(finder, BOARD + "/alerts", action="unsubscribe", area="Lahore").status_code == 302
    assert "Ginger Cat" not in finder.get(BOARD + "?view=alerts").text
    assert post(author, path + "/manage", action="resolve").status_code == 302
    assert guest.get(path + "/photo").status_code == 404
    assert "Ginger" not in guest.get(BOARD).text and review().status_code == 404
    assert post(finder, path + "/message", body="late").status_code == 404
    assert post(finder, path + "/flag", reason="Unsafe photo").status_code == 404
    with app.app_context():
        assert not NoticeMessage.query.count() and PetNotice.query.one().photo is None
