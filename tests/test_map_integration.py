"""Map/web integration adaptations: clinic coordinates, geocoding CLI,
real clinics on Find a Clinic, book pre-select, cache/rate hardening.
No network is ever called (geocoding service is mocked/faked)."""
import io
import json
from unittest.mock import MagicMock, patch

import pytest

from app.extensions import db, limiter
from app.models import Clinic, ClinicService, Role, User, UserRole
from app.services.geocoding import GeocodingService


def _clinic(name, **kw):
    clinic = Clinic(name=name, is_active=True, currency='PKR', **kw)
    db.session.add(clinic)
    db.session.flush()
    return clinic


# --- coordinates + distance -------------------------------------------------

def test_coordinate_validation(app):
    with app.app_context():
        with pytest.raises(ValueError):
            Clinic(name='Bad', latitude=91.0)
        with pytest.raises(ValueError):
            Clinic(name='Bad', longitude=-181.0)
        ok = Clinic(name='Ok', latitude=33.72, longitude=73.055)
        assert ok.has_coordinates
        assert not Clinic(name='None').has_coordinates


def test_distance_from_haversine(app):
    with app.app_context():
        clinic = Clinic(name='F7', latitude=33.7200, longitude=73.0550)
        # F-7 -> G-9 Islamabad is roughly 4.5 km.
        assert 3.5 < clinic.distance_from(33.6844, 73.0339) < 5.5
        assert clinic.distance_from(33.7200, 73.0550) == pytest.approx(0, abs=0.01)
        assert Clinic(name='NoCoords').distance_from(33.7, 73.0) == float('inf')


# --- geocoding service ------------------------------------------------------

class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_geocoding_service_cache_and_user_agent():
    calls = []

    def opener(req, timeout=None):
        calls.append(req)
        return _FakeResponse(json.dumps([{"lat": "33.72", "lon": "73.055"}]).encode())

    svc = GeocodingService(user_agent='PetCare360-Test/1.0', opener=opener,
                           min_interval=0)
    assert svc.geocode('F-7 Markaz, Islamabad') == (33.72, 73.055)
    assert svc.geocode('f-7 markaz, islamabad') == (33.72, 73.055)  # cached
    assert len(calls) == 1
    assert calls[0].headers.get('User-agent') == 'PetCare360-Test/1.0'
    assert svc.geocode('') is None
    assert svc.geocode(None) is None


def test_geocoding_service_rate_limit_and_failure_log(caplog):
    sleeps = []
    times = iter([100.0, 100.0, 100.2, 100.2, 101.5, 101.5])

    def opener(req, timeout=None):
        raise OSError('network down')

    svc = GeocodingService(user_agent='x', opener=opener, min_interval=1.0,
                           sleep=sleeps.append, clock=lambda: next(times))
    with caplog.at_level('WARNING', logger='app.services.geocoding'):
        assert svc.geocode('Somewhere') is None
        assert svc.geocode('Elsewhere') is None
    assert sleeps and sleeps[0] == pytest.approx(0.8, abs=0.05)
    assert 'geocode_failed' in caplog.text


# --- geocode-clinics CLI ----------------------------------------------------

def test_geocode_clinics_cli_fills_and_skips(app, runner):
    with app.app_context():
        located = _clinic('Needs Coords', address='F-7 Markaz', city='Islamabad')
        no_address = _clinic('No Address', address=None, city='Lahore')
        already = _clinic('Already', address='G-9', city='Islamabad',
                          latitude=33.68, longitude=73.03)
        db.session.commit()
        ids = (located.id, no_address.id, already.id)

    fake = MagicMock()
    fake.geocode.return_value = (33.72, 73.055)
    with patch('app.commands.build_geocoding_service', return_value=fake):
        result = runner.invoke(args=['geocode-clinics'])

    assert result.exit_code == 0, result.output
    assert '1 geocoded, 1 failed' in result.output
    assert 'no address' in result.output
    fake.geocode.assert_called_once()
    assert 'F-7 Markaz' in fake.geocode.call_args[0][0]
    with app.app_context():
        assert db.session.get(Clinic, ids[0]).latitude == 33.72
        assert db.session.get(Clinic, ids[1]).latitude is None
        assert db.session.get(Clinic, ids[2]).latitude == 33.68


# --- real clinics on Find a Clinic ------------------------------------------

@pytest.fixture
def discovery_seed(app):
    with app.app_context():
        real = _clinic(
            'RealPaws Clinic', address='F-7 Markaz', city='Islamabad',
            phone='+92 51 555 0100', latitude=33.7205, longitude=73.0560,
        )
        db.session.add(ClinicService(
            clinic_id=real.id, name='Rabies', category='Vaccination',
            price=2500, is_active=True))
        hidden = _clinic('Hidden NoCoords Clinic', address='G-9',
                         city='Islamabad', phone='+92 51 555 0200')
        db.session.commit()
        return {'real_id': real.id, 'hidden_id': hidden.id}


def test_find_a_clinic_includes_real_excludes_coordless(client, discovery_seed):
    resp = client.get('/find-a-clinic')
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'RealPaws Clinic' in html
    assert 'Verified · Bookable' in html
    assert f"/appointments/new?clinic_id={discovery_seed['real_id']}" in html
    assert '/clinics/realpaws-clinic' in html
    assert 'Hidden NoCoords Clinic' not in html
    # Demo listings still present and clearly labelled, after real ones.
    assert 'Demo listing' in html
    assert html.index('RealPaws Clinic') < html.index('Demo — GreenPaws')


def test_real_clinic_profile_by_slug(client, discovery_seed):
    resp = client.get('/clinics/realpaws-clinic')
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'RealPaws Clinic' in html
    assert f"clinic_id={discovery_seed['real_id']}" in html


# --- book pre-select --------------------------------------------------------

@pytest.fixture
def booking_seed(app):
    with app.app_context():
        clinic_a = _clinic('Clinic A', city='Islamabad')
        clinic_b = _clinic('Clinic B', city='Lahore',
                           latitude=31.52, longitude=74.35)
        role = Role.query.filter_by(name='Doctor').first() or Role(name='Doctor')
        db.session.add(role)
        db.session.flush()
        doctor = User(clinic_id=clinic_b.id, email='docb@test.com',
                      username='docb', first_name='Bee', last_name='Doctor',
                      is_active=True)
        doctor.set_password('Pass1234!')
        db.session.add(doctor)
        db.session.flush()
        db.session.add(UserRole(user_id=doctor.id, role_id=role.id))
        db.session.commit()
        return {'a': clinic_a.id, 'b': clinic_b.id, 'doctor': doctor.id}


def test_book_preselect_clinic_and_doctor(auth_client, booking_seed):
    resp = auth_client.get(
        f"/appointments/new?clinic_id={booking_seed['b']}"
        f"&doctor_id={booking_seed['doctor']}")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'Booking at' in html and 'Clinic B' in html
    assert 'Bee Doctor' in html or 'Dr. Bee Doctor' in html


def test_book_preselect_invalid_clinic_ignored(auth_client, booking_seed):
    resp = auth_client.get('/appointments/new?clinic_id=999999&doctor_id=999999')
    assert resp.status_code == 200
    assert 'Booking at' not in resp.get_data(as_text=True)


def test_login_redirect_preserves_booking_choice(client, booking_seed):
    resp = client.get(f"/appointments/new?clinic_id={booking_seed['b']}")
    assert resp.status_code == 302
    location = resp.headers['Location']
    assert '/auth/login' in location
    assert 'next=' in location and f"clinic_id%3D{booking_seed['b']}" in location


# --- cache headers + rate limiting ------------------------------------------

def test_public_page_cacheable_anonymous(client, discovery_seed):
    resp = client.get('/find-a-clinic')
    assert resp.headers.get('Cache-Control') == 'public, max-age=300'


def test_authenticated_pages_no_store(auth_client, discovery_seed):
    assert 'no-store' in auth_client.get('/dashboard').headers['Cache-Control']
    # Even a public URL is private once signed in (personalised nav).
    resp = auth_client.get('/find-a-clinic')
    assert 'no-store' in resp.headers['Cache-Control']
    assert 'public' not in resp.headers['Cache-Control']


def test_public_discovery_rate_limited(app):
    marked = ' '.join(str(fn) for fn in limiter._marked_for_limiting)
    assert 'find_a_clinic' in marked
    assert 'clinic_profile' in marked


def test_admin_settings_saves_coordinates(app, auth_client):
    with app.app_context():
        clinic = _clinic('Settings Clinic', phone='+92 51 555 0300',
                         email='s@test.com', address='F-7', city='Islamabad')
        db.session.commit()
        clinic_id = clinic.id
    resp = auth_client.post('/admin/settings', data={
        'name': 'Settings Clinic', 'phone': '+92 51 555 0300',
        'email': 's@test.com', 'address': 'F-7 Markaz', 'city': 'Islamabad',
        'currency': 'PKR', 'tax_rate': '0', 'invoice_prefix': 'INV-',
        'appointment_slot_length': '30', 'cancellation_notice_hours': '0',
        'latitude': '33.7200', 'longitude': '73.0550',
    })
    assert resp.status_code in (200, 302)
    with app.app_context():
        clinic = db.session.get(Clinic, clinic_id)
        assert clinic.latitude == pytest.approx(33.72)
        assert clinic.longitude == pytest.approx(73.055)
    # Out-of-range latitude is rejected by the form.
    resp = auth_client.post('/admin/settings', data={
        'name': 'Settings Clinic', 'phone': '+92 51 555 0300',
        'email': 's@test.com', 'address': 'F-7 Markaz', 'city': 'Islamabad',
        'currency': 'PKR', 'tax_rate': '0', 'invoice_prefix': 'INV-',
        'appointment_slot_length': '30', 'cancellation_notice_hours': '0',
        'latitude': '133.0', 'longitude': '73.0550',
    })
    assert resp.status_code == 200
    assert 'Latitude must be between' in resp.get_data(as_text=True)
