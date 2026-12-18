import os
import secrets
from pathlib import Path

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def configure_secret(config):
    default = "testing" if config["TESTING"] else "production"
    environment = config.get("APP_ENV", default).strip().lower()
    if environment not in {"production", "development", "testing"}:
        raise RuntimeError("APP_ENV must be production, development or testing.")
    if environment == "testing" and not config["TESTING"]:
        raise RuntimeError("APP_ENV=testing requires a testing application.")

    key = config.get("SECRET_KEY") or ""
    if key.strip().lower() in {
        "",
        "development-only-change-me",
        "replace-with-a-long-random-secret",
        "changeme",
        "change-me",
    }:
        if environment in {"development", "testing"}:
            config["SECRET_KEY"] = secrets.token_hex(32)
        else:
            raise RuntimeError("Set a random SECRET_KEY before starting production.")


def _database_url():
    value = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'map_dev.db'}")
    if value.startswith("postgres://"):
        return value.replace("postgres://", "postgresql+psycopg://", 1)
    if value.startswith("postgresql://") and "+" not in value.split(":", 1)[0]:
        return value.replace("postgresql://", "postgresql+psycopg://", 1)
    return value


class Config:
    APP_ENV = os.getenv("APP_ENV", "production")
    SECRET_KEY = os.getenv("SECRET_KEY")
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
    SPONSORED_PLACEMENTS_ENABLED = os.getenv("SPONSORED_PLACEMENTS_ENABLED", "0") == "1"
    LOST_FOUND_ENABLED = os.getenv("LOST_FOUND_ENABLED", "0") == "1"
    SEARCH_AI_ENABLED = False
    EMERGENCY_FRESHNESS_MINUTES = int(os.getenv("EMERGENCY_FRESHNESS_MINUTES", "30"))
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
    OWNER_SESSION_SECONDS = 12 * 60 * 60
