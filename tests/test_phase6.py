import secrets

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy.exc import IntegrityError

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import AdminUser, PlaceType


class IsolatedConfig(Config):
    APP_ENV = "production"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    MAPTILER_API_KEY = ""


@pytest.mark.parametrize("value", [
    None, "", "  ", "development-only-change-me",
    "replace-with-a-long-random-secret", " ChangeMe ",
])
def test_production_rejects_unsafe_secret(monkeypatch, value):
    monkeypatch.setattr(IsolatedConfig, "SECRET_KEY", value)
    with pytest.raises(RuntimeError, match="SECRET_KEY") as error:
        create_app(IsolatedConfig)
    if value and value.strip():
        assert value not in str(error.value)


def test_production_preserves_configured_secret(monkeypatch):
    key = secrets.token_hex(32)
    monkeypatch.setattr(IsolatedConfig, "SECRET_KEY", key)
    assert create_app(IsolatedConfig).secret_key == key


def test_default_mode_requires_secret():
    class Unconfigured:
        SECRET_KEY = None

    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app(Unconfigured)


@pytest.mark.parametrize("environment", ["testing", "developmnt"])
def test_invalid_runtime_mode_cannot_enable_fallback(monkeypatch, environment):
    monkeypatch.setattr(IsolatedConfig, "APP_ENV", environment)
    monkeypatch.setattr(IsolatedConfig, "SECRET_KEY", None)
    with pytest.raises(RuntimeError, match="APP_ENV"):
        create_app(IsolatedConfig)


@pytest.mark.parametrize("environment", ["development", "testing"])
def test_temporary_keys_are_per_app(monkeypatch, environment):
    monkeypatch.setattr(IsolatedConfig, "APP_ENV", environment)
    monkeypatch.setattr(IsolatedConfig, "TESTING", environment == "testing", raising=False)
    monkeypatch.setattr(IsolatedConfig, "SECRET_KEY", None)
    first = create_app(IsolatedConfig).secret_key
    assert first and first != create_app(IsolatedConfig).secret_key


def test_static_assets_served(app):
    client = app.test_client()
    for filename, expected in (
        ("css/app.css", "text/css"),
        ("css/petcare.css", "text/css"),
        ("js/find_care.js", "javascript"),
    ):
        with client.get("/static/" + filename) as response:
            assert response.status_code == 200
            assert expected in response.mimetype
            assert response.data


def assert_unique_lookups():
    for duplicate in (
        AdminUser(username="existing", password_hash="fixture"),
        PlaceType(key="existing", label="Duplicate"),
    ):
        db.session.add(duplicate)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_unique_lookups_on_fresh_schema(app):
    with app.app_context():
        db.session.add(AdminUser(username="existing", password_hash="fixture"))
        db.session.add(PlaceType(key="existing", label="Original"))
        db.session.commit()
        assert_unique_lookups()


def test_migrated_schema_preserves_rows_and_uniqueness():
    class MigrationConfig(IsolatedConfig):
        APP_ENV = "testing"
        TESTING = True
        SECRET_KEY = None

    app = create_app(MigrationConfig)
    runner = app.test_cli_runner()

    def migrate(*args):
        result = runner.invoke(args=["db", *args])
        assert result.exit_code == 0, (result.output, result.exception)

    migrate("upgrade", "0002_geocoder_tables")
    with app.app_context():
        db.session.add(AdminUser(username="existing", password_hash="fixture"))
        db.session.add(PlaceType(key="existing", label="Original"))
        db.session.commit()

    for direction, target in (
        ("upgrade", "head"),
        ("downgrade", "0002_geocoder_tables"),
        ("upgrade", "head"),
    ):
        migrate(direction, target)
        with app.app_context():
            assert AdminUser.query.one().username == "existing"
            assert PlaceType.query.one().label == "Original"
            assert_unique_lookups()
            with db.engine.connect() as connection:
                if direction == "upgrade":
                    context = MigrationContext.configure(connection)
                    assert compare_metadata(context, db.metadata) == []
                else:
                    for table, column in (("admin_users", "username"), ("place_types", "key")):
                        indexes = sa.inspect(connection).get_indexes(table)
                        assert any(i["name"] == f"ix_{table}_{column}" for i in indexes)
