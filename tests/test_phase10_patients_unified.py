from datetime import UTC, datetime

from app.extensions import db
from app.models import Clinic, Owner, Pet, Role, Species, User, UserRole


def _login_as(client, user):
    with client.session_transaction() as sess:
        sess['_user_id'] = str(user.id)
        sess['_fresh'] = True


def _make_user(clinic_id, username, role_name='Receptionist'):
    role = Role.query.filter_by(name=role_name).first()
    if not role:
        role = Role(name=role_name, description=role_name)
        db.session.add(role)
        db.session.flush()
    user = User(
        username=username,
        email=f'{username}@example.com',
        first_name=username,
        last_name='User',
        clinic_id=clinic_id,
        is_active=True,
    )
    user.set_password('Secret@123')
    db.session.add(user)
    db.session.flush()
    db.session.add(UserRole(user_id=user.id, role_id=role.id))
    return user


def test_unified_patients_search_and_isolation(app, client):
    from app.routes.patients import build_patients_query

    with app.app_context():
        c1 = Clinic(name='Clinic A', is_active=True)
        c2 = Clinic(name='Clinic B', is_active=True)
        cat = Species(name='Cat')
        dog = Species(name='Dog')
        db.session.add_all([c1, c2, cat, dog])
        db.session.flush()

        staff1 = _make_user(c1.id, 'staff_p1', 'Receptionist')
        client_user = _make_user(c1.id, 'client_p1', 'User')

        o_ali = Owner(first_name='Ali', last_name='Khan', phone='+92 300 1234567', email='ali@example.com', clinic_id=c1.id)
        o_nopet = Owner(first_name='Zara', last_name='NoPet', phone='0311-9876543', clinic_id=c1.id)
        o_other = Owner(first_name='Other', last_name='Clinic', phone='03009998888', clinic_id=c2.id)
        db.session.add_all([o_ali, o_nopet, o_other])
        db.session.flush()

        p_bella = Pet(name='Bella', owner_id=o_ali.id, species_id=cat.id, microchip_number='MC-9001')
        p_del = Pet(name='Ghost', owner_id=o_ali.id, species_id=dog.id, deleted_at=datetime.now(UTC))
        p_other = Pet(name='Max', owner_id=o_other.id, species_id=dog.id, microchip_number='MC-OTHER')
        db.session.add_all([p_bella, p_del, p_other])
        db.session.commit()
        ids = {
            'staff1': staff1.id,
            'client': client_user.id,
            'ali': o_ali.id,
            'nopet': o_nopet.id,
            'other': o_other.id,
            'bella': p_bella.id,
        }

    # Client role cannot reach /patients/ or /patients/search.json
    with app.app_context():
        _login_as(client, db.session.get(User, ids['client']))
    assert client.get('/patients/search.json?q=Ali').status_code == 403

    # Staff searches in Clinic A
    with app.app_context():
        _login_as(client, db.session.get(User, ids['staff1']))

    # Full name ("ali khan")
    r_full = client.get('/patients/search.json?q=ali+khan').get_json()['results']
    assert [r['owner_id'] for r in r_full] == [ids['ali']]
    assert [p['id'] for p in r_full[0]['pets']] == [ids['bella']]  # soft-deleted Ghost hidden

    # Phone without dashes/spaces and with 0 prefix instead of +92
    r_phone = client.get('/patients/search.json?q=0300-1234567').get_json()['results']
    assert [r['owner_id'] for r in r_phone] == [ids['ali']]

    # Pet name + microchip
    r_pet = client.get('/patients/search.json?q=Bella').get_json()['results']
    assert r_pet[0]['pets'][0]['matched'] is True
    r_mc = client.get('/patients/search.json?q=MC-9001').get_json()['results']
    assert [r['owner_id'] for r in r_mc] == [ids['ali']]

    # Owner without pets appears
    r_nopet = client.get('/patients/search.json?q=Zara').get_json()['results']
    assert [r['owner_id'] for r in r_nopet] == [ids['nopet']]
    assert r_nopet[0]['pets'] == []

    # Clinic B owner/pet never returned
    assert client.get('/patients/search.json?q=Max').get_json()['results'] == []
    assert client.get('/patients/search.json?q=03009998888').get_json()['results'] == []


def test_user_role_cannot_view_other_owners_or_pets(app, client):
    with app.app_context():
        c = Clinic(name='Sec Clinic', is_active=True)
        cat = Species(name='Cat')
        db.session.add_all([c, cat])
        db.session.flush()

        u_self = _make_user(c.id, 'owner_self', 'User')
        o_self = Owner(first_name='Self', last_name='Owner', phone='03001110000', email='owner_self@example.com', clinic_id=c.id)
        o_other = Owner(first_name='Other', last_name='Owner', phone='03002220000', email='other@example.com', clinic_id=c.id)
        db.session.add_all([o_self, o_other])
        db.session.flush()

        p_self = Pet(name='MyCat', owner_id=o_self.id, species_id=cat.id)
        p_other = Pet(name='SecretCat', owner_id=o_other.id, species_id=cat.id)
        db.session.add_all([p_self, p_other])
        db.session.commit()
        ids = {
            'u_self': u_self.id,
            'o_self': o_self.id,
            'o_other': o_other.id,
            'p_self': p_self.id,
            'p_other': p_other.id,
        }

    with app.app_context():
        _login_as(client, db.session.get(User, ids['u_self']))

    assert client.get('/patients/').status_code == 403
    assert client.get('/owners/').status_code == 403
    assert client.get(f"/owners/{ids['o_other']}").status_code == 403
    assert client.get(f"/pets/{ids['p_other']}").status_code == 403
    assert client.get(f"/pets/{ids['p_self']}").status_code == 200
    assert client.get(f"/owners/{ids['o_self']}").status_code == 200

    # /pets/ only lists own pet, never SecretCat
    pets_html = client.get('/pets/').get_data(as_text=True)
    assert 'MyCat' in pets_html
    assert 'SecretCat' not in pets_html


def test_patients_pagination_query_count_and_cross_links(app, client):
    from sqlalchemy import event

    with app.app_context():
        c = Clinic(name='Perf Clinic', is_active=True)
        cat = Species(name='Cat')
        db.session.add_all([c, cat])
        db.session.flush()
        staff = _make_user(c.id, 'staff_perf', 'Receptionist')

        for i in range(15):
            o = Owner(first_name=f'Client{i:02d}', last_name='Test', phone=f'0300100{i:04d}', clinic_id=c.id)
            db.session.add(o)
            db.session.flush()
            db.session.add(Pet(name=f'PetA{i:02d}', owner_id=o.id, species_id=cat.id))
            db.session.add(Pet(name=f'PetB{i:02d}', owner_id=o.id, species_id=cat.id))
        db.session.commit()
        staff_id = staff.id

    with app.app_context():
        _login_as(client, db.session.get(User, staff_id))

    # Count SQL queries on GET /patients/ (12 owners, 24 pets -> must not scale O(N))
    queries = []

    def _before_exec(conn, cursor, statement, parameters, context, executemany):
        queries.append(statement)

    with app.app_context():
        event.listen(db.engine, 'before_cursor_execute', _before_exec)
        try:
            r1 = client.get('/patients/')
        finally:
            event.remove(db.engine, 'before_cursor_execute', _before_exec)

    assert r1.status_code == 200
    assert len(queries) <= 15  # constant bounded queries, no per-owner/per-pet N+1
    html1 = r1.get_data(as_text=True)
    assert '15 clients found' in html1

    r2 = client.get('/patients/?page=2')
    assert r2.status_code == 200
    assert 'Next' in r2.get_data(as_text=True)

    # Cross-links on pet dossier & owner view
    with app.app_context():
        first_pet = Pet.query.first()
        first_pet_id = first_pet.id
        first_owner_id = first_pet.owner_id
    pet_html = client.get(f'/pets/{first_pet_id}').get_data(as_text=True)
    assert 'Owner Summary' in pet_html
    assert 'Other Pets of This Owner' in pet_html
    owner_html = client.get(f'/owners/{first_owner_id}').get_data(as_text=True)
    assert 'New appointment' in owner_html
