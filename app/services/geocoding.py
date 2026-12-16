import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from flask import current_app

from ..extensions import db
from ..models import GeocoderCache
from .rate_limit import DatabaseRateLimiter


CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class InvalidGeocoderQuery(ValueError):
    pass


class GeocoderThrottled(Exception):
    pass


class GeocoderProviderError(Exception):
    pass


def normalize_query(value, max_length=120):
    cleaned = CONTROL_CHARACTERS.sub(" ", str(value or ""))
    cleaned = " ".join(cleaned.split()).strip()
    if not cleaned:
        raise InvalidGeocoderQuery("Enter an area or place name to search.")
    if len(cleaned) > max_length:
        raise InvalidGeocoderQuery(f"Search is limited to {max_length} characters.")
    return cleaned.casefold()


@dataclass
class NominatimProvider:
    url: str
    user_agent: str
    timeout_seconds: float = 5

    def search(self, query):
        if "@" not in self.user_agent:
            raise GeocoderProviderError("Geocoder User-Agent must include a contact email.")
        params = urlencode(
            {
                "q": query,
                "format": "jsonv2",
                "limit": 5,
                "countrycodes": "pk",
                "addressdetails": 1,
            }
        )
        request = Request(
            f"{self.url}?{params}",
            headers={"Accept": "application/json", "User-Agent": self.user_agent},
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.load(response)
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
            raise GeocoderProviderError("The area search provider is temporarily unavailable.") from exc
        if not isinstance(payload, list):
            raise GeocoderProviderError("The area search provider returned an invalid response.")
        return payload


def _safe_results(payload):
    results = []
    for item in payload or []:
        if not isinstance(item, dict):
            continue
        try:
            lat = float(item.get("lat"))
            lng = float(item.get("lon"))
        except (TypeError, ValueError):
            continue
        if not isfinite(lat) or not isfinite(lng) or not -90 <= lat <= 90 or not -180 <= lng <= 180:
            continue
        label = str(item.get("display_name") or item.get("name") or "").strip()
        if not label:
            continue
        results.append({"label": label[:240], "lat": lat, "lng": lng})
    return results


class GeocodingService:
    def __init__(self, provider, limiter, cache_ttl_seconds=86400, query_max_length=120):
        self.provider = provider
        self.limiter = limiter
        self.cache_ttl_seconds = int(cache_ttl_seconds)
        self.query_max_length = int(query_max_length)

    def search(self, query):
        normalized = normalize_query(query, self.query_max_length)
        now = datetime.now(timezone.utc)
        cached = db.session.get(GeocoderCache, normalized)
        if cached is not None and cached.expires_at:
            expires_at = cached.expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at > now:
                try:
                    return json.loads(cached.results_json), True
                except (TypeError, ValueError):
                    pass

        if not self.limiter.try_acquire("geocoder"):
            raise GeocoderThrottled()

        try:
            provider_payload = self.provider.search(normalized)
        except GeocoderProviderError:
            raise
        except (TimeoutError, OSError, URLError) as exc:
            raise GeocoderProviderError("The area search provider is temporarily unavailable.") from exc
        payload = _safe_results(provider_payload)
        expires_at = now + timedelta(seconds=self.cache_ttl_seconds)
        if cached is None:
            cached = GeocoderCache(query_key=normalized, results_json=json.dumps(payload), expires_at=expires_at)
            db.session.add(cached)
        else:
            cached.results_json = json.dumps(payload)
            cached.expires_at = expires_at
        db.session.commit()
        return payload, False


def build_geocoding_service(app):
    configured = app.config.get("GEOCODER_PROVIDER", "nominatim")
    if hasattr(configured, "search"):
        provider = configured
    elif callable(configured) and configured != "nominatim":
        provider = configured()
    elif configured == "nominatim":
        provider = NominatimProvider(
            url=app.config.get("GEOCODER_URL", "https://nominatim.openstreetmap.org/search"),
            user_agent=app.config.get("GEOCODER_USER_AGENT", "PetCare360Map/1.0 (contact@example.com)"),
            timeout_seconds=app.config.get("GEOCODER_TIMEOUT_SECONDS", 5),
        )
    else:
        raise ValueError(f"Unsupported geocoder provider: {configured}")
    return GeocodingService(
        provider=provider,
        limiter=DatabaseRateLimiter(app.config.get("GEOCODER_RATE_LIMIT_SECONDS", 1), 1),
        cache_ttl_seconds=app.config.get("GEOCODER_CACHE_TTL_SECONDS", 86400),
        query_max_length=app.config.get("GEOCODER_QUERY_MAX_LENGTH", 120),
    )


def geocoding_service():
    return current_app.extensions["geocoding_service"]
