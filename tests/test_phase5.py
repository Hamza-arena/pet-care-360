import threading
from datetime import datetime, timedelta, timezone

import pytest

from app.services.geocoding import GeocoderProviderError, NominatimProvider
from app.models import GeocoderCache
from app.extensions import db
from tests.test_phase1 import login


class FakeProvider:
    def __init__(self, payload=None, error=None):
        self.payload = payload if payload is not None else [
            {"display_name": "Johar Town, Lahore, Punjab, Pakistan", "lat": "31.4697", "lon": "74.2728"}
        ]
        self.error = error
        self.calls = 0
        self.queries = []
        self.lock = threading.Lock()

    def search(self, query):
        with self.lock:
            self.calls += 1
            self.queries.append(query)
        if self.error:
            raise self.error
        return self.payload


def use_provider(app, provider):
    service = app.extensions["geocoding_service"]
    service.provider = provider
    return service


def test_static_asset_urls_include_the_configured_version(app, admin, place_type):
    public_html = app.test_client().get("/find-care").get_data(as_text=True)
    assert "/static/css/app.css?v=test-version" in public_html
    assert "/static/js/find_care.js?v=test-version" in public_html

    client = app.test_client()
    login(client)
    admin_html = client.get("/admin/places/new").get_data(as_text=True)
    assert "/static/css/app.css?v=test-version" in admin_html
    assert "/static/js/place_picker.js?v=test-version" in admin_html


def test_geocode_cache_hit_does_not_call_provider_again(app):
    provider = FakeProvider()
    use_provider(app, provider)
    client = app.test_client()

    first = client.get("/api/geocode?q= Johar\x00 Town,\n Lahore ")
    second = client.get("/api/geocode?q=jOHAR%20town,%20lahore")

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json == second.json
    assert provider.calls == 1
    assert provider.queries == ["johar town, lahore"]


def test_geocode_empty_result_is_success_and_cached(app):
    provider = FakeProvider(payload=[])
    use_provider(app, provider)
    client = app.test_client()

    first = client.get("/api/geocode?q=Nowhere%20Pakistan")
    second = client.get("/api/geocode?q=nowhere%20pakistan")

    assert first.status_code == 200
    assert first.json == {"results": []}
    assert second.json == {"results": []}
    assert provider.calls == 1


def test_geocode_expired_cache_calls_provider_again(app):
    provider = FakeProvider()
    service = use_provider(app, provider)
    client = app.test_client()
    assert client.get("/api/geocode?q=Lahore").status_code == 200
    with app.app_context():
        cache = db.session.get(GeocoderCache, "lahore")
        cache.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.session.commit()
    service.limiter.window_seconds = 0

    response = client.get("/api/geocode?q=Lahore")

    assert response.status_code == 200
    assert provider.calls == 2


@pytest.mark.parametrize("error", [TimeoutError("timeout"), GeocoderProviderError("provider failure")])
def test_geocode_provider_failures_are_not_500(app, error):
    use_provider(app, FakeProvider(error=error))

    response = app.test_client().get("/api/geocode?q=Lahore")

    assert response.status_code == 502
    assert response.json["error"]["code"] == "geocoder_unavailable"
    assert "drop a pin" in response.json["error"]["message"]


def test_geocode_sanitizes_input_and_rejects_empty_or_too_long(app):
    provider = FakeProvider()
    use_provider(app, provider)
    client = app.test_client()

    empty = client.get("/api/geocode?q=%00%09")
    too_long = client.get("/api/geocode", query_string={"q": "x" * 121})

    assert empty.status_code == 400
    assert too_long.status_code == 400
    assert provider.calls == 0


def test_geocode_global_database_limiter_allows_one_concurrent_provider_call(app):
    provider = FakeProvider()
    use_provider(app, provider)
    barrier = threading.Barrier(2)
    responses = []

    def worker(query):
        with app.app_context():
            barrier.wait()
            responses.append(app.test_client().get("/api/geocode", query_string={"q": query}).status_code)

    threads = [
        threading.Thread(target=worker, args=("Lahore one",)),
        threading.Thread(target=worker, args=("Lahore two",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(responses) == [200, 429]
    assert provider.calls == 1


def test_nominatim_adapter_sends_pk_country_and_contact_user_agent(monkeypatch):
    captured = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"[]"

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["user_agent"] = request.get_header("User-agent")
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr("app.services.geocoding.urlopen", fake_urlopen)
    NominatimProvider(
        "https://nominatim.example/search",
        "PetCare360Map/1.0 (ops@example.com)",
        timeout_seconds=4,
    ).search("lahore")

    assert "countrycodes=pk" in captured["url"]
    assert captured["user_agent"] == "PetCare360Map/1.0 (ops@example.com)"
    assert captured["timeout"] == 4
