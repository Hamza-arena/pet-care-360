"""Draw-a-search area, radius + nearest fallback, and the map pipeline
feed/importer. JS geo logic is exercised through node against the real
find-clinic-core.js; the importer is the standalone pipeline script."""
import importlib.util
import json
import os
import sqlite3
import subprocess

import pytest

from app.extensions import db
from app.models import Clinic, ClinicService

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CORE_JS = os.path.join(REPO, 'app', 'static', 'js', 'find-clinic-core.js')
IMPORTER = os.path.abspath(os.path.join(
    REPO, '..', 'pipeline', 'map_importer.py'))


def _node(script):
    result = subprocess.run(
        ['node', '-e', script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


# --- JS core: point-in-polygon / radius / nearest ---------------------------

def test_point_in_polygon_draw_filter():
    out = _node(f"""
      const core = require({json.dumps(CORE_JS)});
      // Polygon around F-7/G-9 Islamabad, excluding Bahria Town.
      const poly = [[73.00,33.66],[73.09,33.66],[73.09,33.74],[73.00,33.74]];
      const clinics = [
        {{slug:'f7', lat:33.7205, lng:73.0560}},
        {{slug:'g9', lat:33.6850, lng:73.0345}},
        {{slug:'bahria', lat:33.5210, lng:73.1010}},
        {{slug:'edge', lat:33.66, lng:73.05}}
      ];
      console.log(JSON.stringify({{
        inside: core.insidePolygon(clinics, poly).map(c => c.slug),
        centroid: core.polygonCentroid(poly),
        simplified: core.simplifyPolygon(
          Array.from({{length: 200}}, (_, i) => [73 + i * 0.0001, 33.7 + Math.sin(i) * 0.01]), 24).length
      }}));
    """)
    assert out['inside'] == ['f7', 'g9', 'edge']
    assert out['centroid']['lat'] == pytest.approx(33.70, abs=0.01)
    assert out['simplified'] <= 24


def test_radius_filter_and_nearest_fallback():
    out = _node(f"""
      const core = require({json.dumps(CORE_JS)});
      const clinics = [
        {{slug:'f7', name:'F7 Clinic', city:'Islamabad', lat:33.7205, lng:73.0560}},
        {{slug:'bahria', name:'Bahria Clinic', city:'Rawalpindi', lat:33.5210, lng:73.1010}}
      ];
      // Centre far north of Islamabad: nothing within 5/20 km.
      const far = {{lat: 34.20, lng: 73.05}};
      const nearest = core.nearestClinic(clinics, far, 20);
      console.log(JSON.stringify({{
        within5: core.withinRadius(clinics, far, 5).length,
        within20: core.withinRadius(clinics, far, 20).length,
        within60: core.withinRadius(clinics, far, 60).map(c => c.slug),
        nearestSlug: nearest.slug,
        nearestKm: nearest.distance_km,
        f7ToBahria: core.haversineKm(33.7205, 73.0560, 33.5210, 73.1010)
      }}));
    """)
    assert out['within5'] == 0
    assert out['within20'] == 0
    assert out['within60'] == ['f7']
    assert out['nearestSlug'] == 'f7'
    assert 50 < out['nearestKm'] < 56
    assert 21 < out['f7ToBahria'] < 24


# --- template markup --------------------------------------------------------

def test_find_clinic_page_has_draw_radius_and_fallback(client):
    html = client.get('/find-a-clinic').get_data(as_text=True)
    for marker in ('Draw area', 'Edit area', 'Draw again', 'Clear area',
                   'data-radius="5"', 'data-radius="10"', 'data-radius="20"',
                   'data-expand-radius="40"', 'data-expand-radius="50"',
                   'nearestFallback', 'mapCountPill', 'find-clinic-core.js'):
        assert marker in html, marker


# --- pipeline feed ----------------------------------------------------------

def _seed_clinic(name='Feed Vet Clinic', **kw):
    defaults = dict(is_active=True, currency='PKR', city='Islamabad',
                    address='F-7 Markaz', phone='+92 51 000 0000',
                    email='feed@example.com',
                    latitude=33.7205, longitude=73.0560)
    defaults.update(kw)
    clinic = Clinic(name=name, **defaults)
    db.session.add(clinic)
    db.session.flush()
    db.session.add(ClinicService(
        clinic_id=clinic.id, name='Checkup', category='Consultation',
        price=2000, duration_minutes=30, is_active=True))
    db.session.commit()
    return clinic


def test_map_feed_public_safe_fields(client, app):
    with app.app_context():
        clinic = _seed_clinic()
        _seed_clinic(name='No Coords Clinic', latitude=None, longitude=None)
        inactive = _seed_clinic(name='Inactive Clinic')
        inactive.is_active = False
        db.session.commit()
        clinic_id = clinic.id
    resp = client.get('/api/map/clinics')
    assert resp.status_code == 200
    data = resp.get_json()
    assert data['version'] == 1
    assert data['count'] == 1
    entry = data['clinics'][0]
    assert entry['clinic_id'] == clinic_id
    assert entry['latitude'] == 33.7205
    assert entry['services'] == ['Consultation']
    assert entry['bookable'] is True
    assert entry['profile_url'].endswith('/clinics/feed-vet-clinic')
    assert f'clinic_id={clinic_id}' in entry['booking_url']
    # No private/internal fields without the key.
    assert 'email' not in entry and 'updated_at' not in entry


def test_map_feed_internal_key_unlocks_sync_fields(client, app):
    with app.app_context():
        _seed_clinic()
    app.config['MAP_PIPELINE_API_KEY'] = 'test-pipeline-key'
    wrong = client.get('/api/map/clinics',
                       headers={'X-Internal-Key': 'wrong'}).get_json()
    assert 'email' not in wrong['clinics'][0]
    right = client.get('/api/map/clinics',
                       headers={'X-Internal-Key': 'test-pipeline-key'}).get_json()
    assert right['clinics'][0]['email'] == 'feed@example.com'
    assert right['clinics'][0]['updated_at']


# --- standalone importer ----------------------------------------------------

def _load_importer():
    spec = importlib.util.spec_from_file_location('map_importer', IMPORTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _feed(*clinics):
    return {'version': 1, 'count': len(clinics), 'clinics': list(clinics)}


def _feed_clinic(clinic_id=1, name='Feed Vet Clinic', **kw):
    base = {
        'clinic_id': clinic_id, 'name': name, 'slug': 'feed-vet-clinic',
        'city': 'Islamabad', 'address': 'F-7 Markaz', 'phone': '+925100000000',
        'latitude': 33.7205, 'longitude': 73.0560,
        'services': ['Consultation'], 'hours_label': '9:00 AM – 10:00 PM',
        'open_hour': 9, 'close_hour': 22, 'bookable': True,
        'profile_url': 'https://example.com/clinics/feed-vet-clinic',
        'booking_url': 'https://example.com/appointments/new?clinic_id=1',
        'updated_at': '2026-12-19T15:00:00+00:00',
    }
    base.update(kw)
    return base


def test_importer_upsert_idempotent_and_deactivates(tmp_path):
    importer = _load_importer()
    db_path = str(tmp_path / 'map_places.db')

    summary = importer.import_feed(_feed(_feed_clinic()), db_path)
    assert summary == {'inserted': 1, 'updated': 0, 'unchanged': 0, 'deactivated': 0}

    # Replay: no changes.
    summary = importer.import_feed(_feed(_feed_clinic()), db_path)
    assert summary == {'inserted': 0, 'updated': 0, 'unchanged': 1, 'deactivated': 0}

    # Changed phone + a map-only place that must stay untouched.
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO places (name, is_active) VALUES ('Map Only Place', 1)")
    conn.commit(); conn.close()
    summary = importer.import_feed(
        _feed(_feed_clinic(phone='+925199999999')), db_path)
    assert summary['updated'] == 1

    # Clinic disappears from feed: deactivated, not deleted.
    summary = importer.import_feed(_feed(), db_path)
    assert summary['deactivated'] == 1
    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        'SELECT name, clinic_id, is_active FROM places ORDER BY id').fetchall()
    conn.close()
    assert rows == [('Feed Vet Clinic', 1, 0), ('Map Only Place', None, 1)]


def test_importer_dry_run_writes_nothing(tmp_path):
    importer = _load_importer()
    db_path = str(tmp_path / 'map_places.db')
    summary = importer.import_feed(_feed(_feed_clinic()), db_path, dry_run=True)
    assert summary['inserted'] == 1
    conn = sqlite3.connect(db_path)
    count = conn.execute('SELECT COUNT(*) FROM places').fetchone()[0]
    conn.close()
    assert count == 0


def test_importer_rejects_bad_feed(tmp_path):
    importer = _load_importer()
    with pytest.raises(ValueError):
        importer.import_feed({'clinics': [{'name': 'No ID'}]},
                             str(tmp_path / 'x.db'))
    with pytest.raises(ValueError):
        importer.import_feed(_feed(_feed_clinic(latitude=None)),
                             str(tmp_path / 'x.db'))
