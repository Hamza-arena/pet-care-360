"""Nominatim geocoding for clinic addresses.

Adapted from the map branch's geocoding service into the single app:
in-process cache with TTL, a shared 1-request/second rate limit
(Nominatim usage policy), a proper User-Agent from config, and
structured warning logs on failure instead of silent swallowing.

Only used by the ``flask geocode-clinics`` CLI (admin/backfill path) —
never called from public request handlers, and never in tests
(the service is injected/mocked there).
"""
import json
import logging
import time
import urllib.parse
import urllib.request

from flask import current_app

logger = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"


class GeocodingService:
    def __init__(self, user_agent, cache_ttl=86400, min_interval=1.0,
                 opener=None, sleep=time.sleep, clock=time.monotonic):
        self.user_agent = user_agent
        self.cache_ttl = cache_ttl
        self.min_interval = min_interval
        self._opener = opener or urllib.request.urlopen
        self._sleep = sleep
        self._clock = clock
        self._cache = {}  # normalised address -> (expires_at, result|None)
        self._last_call_at = None

    def geocode(self, address):
        """Return (latitude, longitude) or None. Cached + rate-limited."""
        if not address or not address.strip():
            return None
        key = address.strip().lower()
        now = self._clock()
        cached = self._cache.get(key)
        if cached and cached[0] > now:
            return cached[1]
        result = self._geocode_uncached(address.strip())
        self._cache[key] = (now + self.cache_ttl, result)
        return result

    def _wait_for_rate_limit(self):
        if self._last_call_at is None:
            return
        elapsed = self._clock() - self._last_call_at
        if elapsed < self.min_interval:
            self._sleep(self.min_interval - elapsed)

    def _geocode_uncached(self, address):
        params = urllib.parse.urlencode({
            "q": address,
            "format": "json",
            "limit": 1,
        })
        req = urllib.request.Request(
            f"{NOMINATIM_URL}?{params}",
            headers={"User-Agent": self.user_agent},
        )
        self._wait_for_rate_limit()
        self._last_call_at = self._clock()
        try:
            with self._opener(req, timeout=10) as resp:
                data = json.loads(resp.read().decode())
            if data:
                lat, lng = float(data[0]["lat"]), float(data[0]["lon"])
                if -90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0:
                    return (lat, lng)
                logger.warning(
                    "geocode_out_of_range",
                    extra={"address": address, "latitude": lat, "longitude": lng},
                )
                return None
            logger.warning("geocode_no_result", extra={"address": address})
            return None
        except Exception as exc:  # noqa: BLE001 - logged, caller decides
            logger.warning(
                "geocode_failed",
                extra={"address": address, "error": str(exc)},
            )
            return None


def build_geocoding_service():
    return GeocodingService(
        user_agent=current_app.config.get("GEOCODER_USER_AGENT", "PetCare360/1.0"),
    )
