from pathlib import Path
import os
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest

from app import create_app
from app.extensions import db
from app.models import AdminUser, PlaceType


@pytest.fixture
def app():
    configured_database_url = os.getenv("TEST_DATABASE_URL")
    test_db_path = Path.cwd() / "phase_test.sqlite"
    if not configured_database_url and test_db_path.exists():
        test_db_path.unlink()
    database_url = configured_database_url or f"sqlite:///{test_db_path}"
    if database_url.startswith("postgresql://"):
        database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)

    class TestConfig:
        TESTING = True
        SECRET_KEY = "test-secret-key-that-is-long-enough"
        SQLALCHEMY_DATABASE_URI = database_url
        SQLALCHEMY_TRACK_MODIFICATIONS = False
        WTF_CSRF_TIME_LIMIT = 3600
        MAP_STYLE_URL = "https://demotiles.maplibre.org/style.json"
        MAPTILER_API_KEY = ""
        STATIC_ASSET_VERSION = "test-version"
        GEOCODER_RATE_LIMIT_SECONDS = 1
        GEOCODER_CACHE_TTL_SECONDS = 86400
        GEOCODER_QUERY_MAX_LENGTH = 120
        LOGIN_MAX_FAILURES = 3
        LOGIN_WINDOW_SECONDS = 900

    test_app = create_app(TestConfig)
    with test_app.app_context():
        db.create_all()
    yield test_app
    with test_app.app_context():
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
    if not configured_database_url and test_db_path.exists():
        test_db_path.unlink()


@pytest.fixture
def admin(app):
    with app.app_context():
        user = AdminUser(username="admin")
        user.set_password("a-secure-password-123")
        db.session.add(user)
        db.session.commit()
        return user.id


@pytest.fixture
def place_type(app):
    with app.app_context():
        value = PlaceType(key="vet_clinic", label="Vet Clinic")
        db.session.add(value)
        db.session.commit()
        return value.id
