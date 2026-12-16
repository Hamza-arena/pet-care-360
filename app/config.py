import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


def _database_url():
    value = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'map_dev.db'}")
    if value.startswith("postgres://"):
        return value.replace("postgres://", "postgresql+psycopg://", 1)
    if value.startswith("postgresql://") and "+" not in value.split(":", 1)[0]:
        return value.replace("postgresql://", "postgresql+psycopg://", 1)
    return value


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY") or "development-only-change-me"
    SQLALCHEMY_DATABASE_URI = _database_url()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    WTF_CSRF_TIME_LIMIT = 3600
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"

    MAPTILER_STYLE_URL = os.getenv(
        "MAPTILER_STYLE_URL",
        "https://api.maptiler.com/maps/streets-v2/style.json",
    )
    MAPTILER_API_KEY = os.getenv("MAPTILER_API_KEY", "")
    MAP_STYLE_URL = MAPTILER_STYLE_URL
    MAP_ATTRIBUTION = os.getenv(
        "MAP_ATTRIBUTION",
        "Map data © OpenStreetMap contributors · Map style © MapTiler",
    )
    HIGHLIGHT_COUNT = max(1, int(os.getenv("HIGHLIGHT_COUNT", "3")))
    STATIC_ASSET_VERSION = os.getenv("STATIC_ASSET_VERSION", "dev")

    GEOCODER_PROVIDER = os.getenv("GEOCODER_PROVIDER", "nominatim")
    GEOCODER_URL = os.getenv("GEOCODER_URL", "https://nominatim.openstreetmap.org/search")
    GEOCODER_USER_AGENT = os.getenv(
        "GEOCODER_USER_AGENT",
        "PetCare360Map/1.0 (contact@example.com)",
    )
    GEOCODER_TIMEOUT_SECONDS = float(os.getenv("GEOCODER_TIMEOUT_SECONDS", "5"))
    GEOCODER_CACHE_TTL_SECONDS = int(os.getenv("GEOCODER_CACHE_TTL_SECONDS", "86400"))
    GEOCODER_RATE_LIMIT_SECONDS = float(os.getenv("GEOCODER_RATE_LIMIT_SECONDS", "1"))
    GEOCODER_QUERY_MAX_LENGTH = int(os.getenv("GEOCODER_QUERY_MAX_LENGTH", "120"))

    LOGIN_MAX_FAILURES = 5
    LOGIN_WINDOW_SECONDS = 900
