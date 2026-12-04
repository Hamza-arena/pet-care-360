from datetime import timedelta

from app.extensions import db
from app.models import Clinic, Owner, Pet, Role, Species, User, UserRole


def _login_as(client, user):
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user.id)
        sess['_fresh'] = True


def _make_user(clinic_id, username, role_name='Staff'):
    role = Role.query.filter_by(name=role_name).first()
    if not role:
        role = Role(name=role_name, description=role_name)
        db.session.add(role)
        db.session.flush()
    user = User(
        username=username,
        email=f'{username}@example.com',
        first_name=username,
        last_name='Tester',
        clinic_id=clinic_id,
        is_active=True,
    )
    user.set_password('Secret@123')
    db.session.add(user)
    db.session.flush()
    db.session.add(UserRole(user_id=user.id, role_id=role.id))
    return user


def test_quick_create_staff_only_and_atomic_rollback(app, client):
    with app.app_context():
        c1 = Clinic(name='Clinic One', is_active=True)
        c2 = Clinic(name='Clinic Two', is_active=True)
        sp = Species(name='Canine')
        db.session.add_all([c1, c2, sp])
        db.session.flush()

        pet_owner_user = _make_user(c1.id, 'client_user', 'User')
        staff1 = _make_user(c1.id, 'staff_one', 'Receptionist')
        staff2 = _make_user(c2.id, 'staff_two', 'Receptionist')
        o2 = Owner(first_name='Other', last_name='Clinic', phone='03009998888', clinic_id=c2.id)
        db.session.add(o2)
        db.session.commit()
        ids = {
            'c1': c1.id,
            'sp': sp.id,
            'user': pet_owner_user.id,
            'staff1': staff1.id,
            'staff2': staff2.id,
        }

    # Unauthenticated rejected
    assert client.post('/pets/quick-create', json={}).status_code in (302, 401)

    # Non-staff User role rejected
    with app.app_context():
        _login_as(client, db.session.get(User, ids['user']))
    assert client.post('/pets/quick-create', json={}).status_code == 403

    # Staff 1: atomic rollback when pet validation fails (missing pet name) -> owner NOT created
    with app.app_context():
        _login_as(client, db.session.get(User, ids['staff1']))
    r_fail = client.post('/pets/quick-create', json={
        'owner': {'first_name': 'Zain', 'last_name': 'Ali', 'phone': '03001112233'},
        'pet': {'name': '', 'species_id': ids['sp']},
    })
    assert r_fail.status_code == 400
    assert r_fail.get_json()['ok'] is False
    with app.app_context():
        assert Owner.query.filter_by(phone='03001112233').count() == 0

    # Staff 1: duplicate phone check never leaks Clinic Two's owner
    r_chk = client.get('/owners/check-phone?phone=0300-9998888')
    assert r_chk.status_code == 200
    assert r_chk.get_json()['matches'] == []

    # Staff 1: valid quick-create creates owner + pet in Clinic One
    r_ok = client.post('/pets/quick-create', json={
        'owner': {'first_name': 'Zain', 'last_name': 'Ali', 'phone': '03001112233'},
        'pet': {'name': 'Coco', 'species_id': ids['sp'], 'gender': 'Female'},
    })
    assert r_ok.status_code == 201
    data = r_ok.get_json()
    assert data['ok'] is True
    assert data['pet']['text'] == 'Coco (Canine)'
    assert '03001112233' in data['pet']['sub']

    # Duplicate phone rejected with 409 unless confirm_duplicate=True
    r_dup = client.post('/pets/quick-create', json={
        'owner': {'first_name': 'Zain2', 'last_name': 'Ali', 'phone': '0300-1112233'},
        'pet': {'name': 'Milo', 'species_id': ids['sp']},
    })
    assert r_dup.status_code == 409
    assert len(r_dup.get_json()['duplicates']) == 1

    # Owner-only quick-create
    r_owner = client.post('/owners/quick-create', json={
        'first_name': 'Sana',
        'last_name': 'Tariq',
        'phone': '03112223344',
    })
    assert r_owner.status_code == 201
    assert r_owner.get_json()['ok'] is True


def test_safe_next_redirect_and_open_redirect_blocked(app, client):
    from app.utils.redirects import is_safe_next_url

    assert is_safe_next_url('/appointments/new') is True
    assert is_safe_next_url('/appointments/new?foo=bar') is True
    assert is_safe_next_url('https://evil.example/phish') is False
    assert is_safe_next_url('//evil.example/phish') is False
    assert is_safe_next_url('/\\evil.example') is False

    with app.app_context():
        c = Clinic(name='Redirect Clinic', is_active=True)
        sp = Species(name='Feline')
        db.session.add_all([c, sp])
        db.session.flush()
        staff = _make_user(c.id, 'staff_redir', 'Receptionist')
        owner = Owner(first_name='Bilal', last_name='Khan', phone='03005556677', clinic_id=c.id)
        db.session.add(owner)
        db.session.commit()
        ids = {'staff': staff.id, 'owner': owner.id, 'sp': sp.id}

    with app.app_context():
        _login_as(client, db.session.get(User, ids['staff']))

    # Valid relative next= redirects back with ?pet_id=<new_id>
    r_ok = client.post('/pets/new?next=/appointments/new', data={
        'next': '/appointments/new',
        'name': 'Luna',
        'owner_id': str(ids['owner']),
        'species_id': str(ids['sp']),
        'gender': 'Female',
        'status': 'Active',
    })
    assert r_ok.status_code == 302
    assert '/appointments/new?pet_id=' in r_ok.headers['Location']

    # Open redirect attempt is ignored and falls back to pets.view
    r_evil = client.post('/pets/new', data={
        'next': 'https://evil.example/steal',
        'name': 'Shadow',
        'owner_id': str(ids['owner']),
        'species_id': str(ids['sp']),
        'gender': 'Male',
        'status': 'Active',
    })
    assert r_evil.status_code == 302
    assert 'evil.example' not in r_evil.headers['Location']
    assert r_evil.headers['Location'].endswith(f"/pets/{Pet.query.filter_by(name='Shadow').first().id if False else ''}") or '/pets/' in r_evil.headers['Location']


def test_csrf_enforced_and_e2e_appointment_with_quick_created_pet(app, client):
    import re
    from datetime import date
    from decimal import Decimal
    from app import create_app
    from app.models import Appointment, AppointmentType
    from tests.conftest import TestingConfig

    class CsrfTestingConfig(TestingConfig):
        WTF_CSRF_ENABLED = True

    csrf_app = create_app(CsrfTestingConfig)
    with csrf_app.app_context():
        db.create_all()
        c = Clinic(name='CSRF Clinic', is_active=True)
        sp = Species(name='Canine')
        apt_type = AppointmentType(name='General', duration_minutes=30, base_fee=Decimal('500.00'))
        db.session.add_all([c, sp, apt_type])
        db.session.flush()
        doc = _make_user(c.id, 'doc_csrf', 'Doctor')
        db.session.commit()
        ids = {'c': c.id, 'sp': sp.id, 'apt_type': apt_type.id, 'doc': doc.id}

    csrf_client = csrf_app.test_client()
    with csrf_client.session_transaction() as sess:
        sess['_user_id'] = str(ids['doc'])
        sess['_fresh'] = True

    # 1. POST without CSRF token must be rejected (400)
    r_no_csrf = csrf_client.post('/pets/quick-create', json={
        'owner': {'first_name': 'A', 'last_name': 'B', 'phone': '03001119999'},
        'pet': {'name': 'NoCsrf', 'species_id': ids['sp']},
    })
    assert r_no_csrf.status_code == 400

    # 2. Extract CSRF token from <meta name="csrf-token"> on /appointments/new
    page = csrf_client.get('/appointments/new')
    assert page.status_code == 200
    m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page.get_data(as_text=True))
    assert m is not None
    token = m.group(1)

    # 3. Quick-create owner + pet with X-CSRFToken
    r_ok = csrf_client.post(
        '/pets/quick-create',
        json={
            'owner': {'first_name': 'Hina', 'last_name': 'Malik', 'phone': '03001119999'},
            'pet': {'name': 'Buddy', 'species_id': ids['sp'], 'gender': 'Male'},
        },
        headers={'X-CSRFToken': token},
    )
    assert r_ok.status_code == 201
    new_pet_id = r_ok.get_json()['pet']['id']

    # 4. Book appointment with the newly quick-created pet
    r_apt = csrf_client.post('/appointments/new', data={
        'csrf_token': token,
        'pet_id': str(new_pet_id),
        'doctor_id': str(ids['doc']),
        'clinic_id': str(ids['c']),
        'appointment_type_id': str(ids['apt_type']),
        'appointment_date': (date.today() + timedelta(days=1)).isoformat(),
        'appointment_time': '14:30',
        'reason': 'Walk-in checkup',
    }, follow_redirects=False)
    assert r_apt.status_code == 302
    with csrf_app.app_context():
        assert Appointment.query.filter_by(pet_id=new_pet_id).count() == 1
        db.session.remove()
        db.drop_all()
