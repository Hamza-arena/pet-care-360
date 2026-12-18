"""Run Playwright against an ephemeral local Flask app with synthetic data."""

import os
import secrets
import subprocess
from threading import Thread
from time import time

from werkzeug.serving import make_server
from werkzeug.security import generate_password_hash


def main():
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    from app import create_app
    from app.config import Config
    from app.extensions import db
    from app.models import AdminUser, Business, Category, Offering, Place, PlaceType, Service, Species
    from app.services.clinic import Inventory, Snapshot
    from app.models import Appointment, BusinessOwner, PetOwner

    class SampleClinic:
        """Accept a request once, then simulate a lost response."""

        def __init__(self):
            self.start = int(time()) + 172800
            self.records = {}

        def inventory(self, place_id):
            return Inventory(int(time()), (self.start,))

        def lookup(self, place_id, reference):
            return self.records.get((place_id, reference))

        def submit(self, command):
            self.records.setdefault((command.place_id, command.reference), Snapshot(
                command.place_id, command.reference, command.request_key, command.reference,
                command.request_key, 1, "confirmed", command.starts_at,
            ))
            raise TimeoutError()

    class SampleGeocoder:
        def search(self, query):
            return [dict(display_name="Maple Square", lat=31.1906, lon=74.4604)]

    class BrowserConfig(Config):
        APP_ENV = "testing"
        TESTING = True
        SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        SECRET_KEY = secrets.token_hex(32)
        SESSION_COOKIE_SECURE = False
        MAP_STYLE_URL = "https://map.invalid/style.json"
        MAPTILER_API_KEY = ""
        GEOCODER_URL = "https://geocoder.invalid/search"
        GEOCODER_PROVIDER = SampleGeocoder()
        SPONSORED_PLACEMENTS_ENABLED = True
        LOST_FOUND_ENABLED = True

    app = create_app(BrowserConfig)
    with app.app_context():
        db.create_all()
        password = secrets.token_hex(24)
        admin = AdminUser(username="browseradmin")
        admin.set_password(password)
        place = Place(
            name="Sample", business=Business(name="Sample Group"), phone="+92 300 1234567", whatsapp="+92 300 1234567",
            place_type=PlaceType(key="vet_clinic", label="Vet Clinic",
                                 category=Category(key="health", label="Health")),
            offerings=[
                Offering(service=Service(key="exam", label="Consultation"), species=Species(key="cat", label="Cats")),
                Offering(service=Service(key="groom", label="Grooming"), species=Species(key="dog", label="Dogs")),
            ],
            latitude=31.1906, longitude=74.4604, is_public=True,
        )
        db.session.add_all([admin, place])
        db.session.commit()
        visit_password = secrets.token_hex(24)
        visitor = PetOwner(username="visit_fixture", password_hash=generate_password_hash(visit_password))
        responder = PetOwner(username="response_fixture", password_hash=generate_password_hash(visit_password))
        db.session.add(responder)
        db.session.flush()
        db.session.add(BusinessOwner(business_id=place.business.id, owner_id=responder.id))
        db.session.add(Appointment(
            id=secrets.token_hex(16), place=place, owner=visitor, state="completed",
            mode="internal", starts_at=int(time()) - 86400, request_key=secrets.token_hex(16),
        ))
        db.session.commit()
        app.config["CLINIC_ADAPTERS"] = {place.id: SampleClinic()}
        env = dict(
            os.environ, MAP_BROWSER_FIXTURES="1", MAP_ADMIN_USERNAME=admin.username, MAP_ADMIN_PASSWORD=password,
            MAP_VISIT_PASSWORD=visit_password,
            MAP_BUSINESS_ID=str(place.business.id),
            MAP_EXISTING_PLACE_ID=str(place.id), MAP_EXPECTED_LAT=str(place.latitude),
            MAP_EXPECTED_LNG=str(place.longitude),
        )

    with make_server("127.0.0.1", 0, app) as server:
        env["BASE_URL"] = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            args = ["node", "node_modules/@playwright/test/cli.js", "test", "--workers=1"]
            if env.get("MAP_BENCHMARK") == "1":
                args.append("map_performance.spec.mjs")
            return subprocess.call(args, env=env)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    raise SystemExit(main())
