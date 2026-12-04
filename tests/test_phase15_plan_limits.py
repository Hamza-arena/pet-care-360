from datetime import datetime, timezone

import pytest

from app.extensions import db
from app.models import Clinic, Role, User, UserRole
from app.utils.plans import apply_clinic_plan, count_active_staff
from app.utils.subscription import check_pet_quota, check_user_quota

UTC = timezone.utc


def _ensure_roles():
    out = {}
    for name in ('Admin', 'Doctor', 'Receptionist', 'User', 'SuperAdmin'):
        r = Role.query.filter_by(name=name).first()
        if not r:
            r = Role(name=name)
            db.session.add(r)
            db.session.flush()
        out[name] = r
    return out


def _make_user(clinic_id, username, email, role, is_active=True, deleted=False):
    u = User(
        clinic_id=clinic_id,
        username=username,
        email=email,
        first_name=username,
        last_name='Tester',
        is_active=is_active,
    )
    u.set_password('Pass1234!')
    if deleted:
        u.deleted_at = datetime.now(UTC)
    db.session.add(u)
    db.session.flush()
    db.session.add(UserRole(user_id=u.id, role_id=role.id))
    return u


def _login(client, email):
    return client.post('/auth/login', data={'email': email, 'password': 'Pass1234!'}, follow_redirects=True)


def test_enterprise_stale_defaults_and_staff_quota_rules(client, app):
    with app.app_context():
        roles = _ensure_roles()
        # Enterprise clinic with NULL overrides gets 100 staff / 100000 pets
        ent = Clinic(name='Enterprise Vet', subscription_plan='Enterprise', subscription_status='active')
        db.session.add(ent)
        db.session.flush()
        assert ent.effective_max_users == 100
        assert ent.effective_max_pets == 100000

        # Starter clinic with 3 active staff + 2 pet owners + 1 deactivated + 1 removed
        starter = Clinic(name='Starter Vet', subscription_plan='Starter', subscription_status='active')
        db.session.add(starter)
        db.session.flush()

        admin_u = _make_user(starter.id, 'st_admin', 'st_admin@test.com', roles['Admin'])
        doc_u = _make_user(starter.id, 'st_doc', 'st_doc@test.com', roles['Doctor'])
        rec_u = _make_user(starter.id, 'st_rec', 'st_rec@test.com', roles['Receptionist'])
        # Pet owners must NOT count
        _make_user(starter.id, 'st_owner1', 'st_owner1@test.com', roles['User'])
        _make_user(starter.id, 'st_owner2', 'st_owner2@test.com', roles['User'])
        # Deactivated & soft-deleted staff must NOT count
        inact_u = _make_user(starter.id, 'st_inact', 'st_inact@test.com', roles['Doctor'], is_active=False)
        _make_user(starter.id, 'st_del', 'st_del@test.com', roles['Doctor'], is_active=False, deleted=True)
        db.session.commit()

        assert count_active_staff(starter.id) == 3
        assert starter.can_add_user(3) is False
        with pytest.raises(Exception) as exc_info:
            check_user_quota(starter)
        assert 'Staff limit reached (3 of 3 on the Starter plan)' in str(exc_info.value)

        starter_id = starter.id
        inact_id = inact_u.id
        admin_role_id = roles['Doctor'].id

    # Login as Starter Admin: /admin/staff shows 3 / 3 staff + warning badge + link to /subscription/status
    _login(client, 'st_admin@test.com')
    r_staff = client.get('/admin/staff')
    assert r_staff.status_code == 200
    assert b'3 / 3 staff' in r_staff.data
    assert b'tone-warning' in r_staff.data
    assert b'/subscription/status' in r_staff.data

    # 4th staff creation blocked with new usage message
    r_add = client.post(
        '/admin/staff/new',
        data={
            'first_name': 'Fourth',
            'last_name': 'Staff',
            'email': 'fourth@test.com',
            'username': 'fourth_staff',
            'phone': '03001112233',
            'role_id': admin_role_id,
            'clinic_id': str(starter_id),
        },
        follow_redirects=True,
    )
    assert r_add.status_code == 200
    assert b'Staff limit reached (3 of 3 on the Starter plan). Upgrade to add more.' in r_add.data

    # Reactivating deactivated staff is also blocked at the limit
    r_act = client.post(f'/admin/staff/{inact_id}/activate', follow_redirects=True)
    assert r_act.status_code == 200
    assert b'Staff limit reached (3 of 3 on the Starter plan). Upgrade to add more.' in r_act.data
    with app.app_context():
        assert db.session.get(User, inact_id).is_active is False

    # Upgrading to Professional lifts the limit and allows reactivation
    r_up = client.post('/subscription/activate', data={'plan_name': 'Professional'}, follow_redirects=True)
    assert r_up.status_code == 200
    with app.app_context():
        c = db.session.get(Clinic, starter_id)
        assert c.subscription_plan == 'Professional'
        assert c.effective_max_users == 10
        assert c.max_users is None

    r_act2 = client.post(f'/admin/staff/{inact_id}/activate', follow_redirects=True)
    assert r_act2.status_code == 200
    with app.app_context():
        assert db.session.get(User, inact_id).is_active is True


def test_override_wins_pet_quota_and_sync_cli_command(app, runner):
    with app.app_context():
        # Explicit SuperAdmin override wins over Starter plan
        c_override = Clinic(
            name='VIP Starter',
            subscription_plan='Starter',
            subscription_status='active',
            max_users=50,
            max_pets=500,
        )
        # Bad Enterprise row with stale Starter defaults (3 / 100)
        c_bad = Clinic(
            name='Broken Enterprise',
            subscription_plan='Enterprise',
            subscription_status='active',
            max_users=3,
            max_pets=100,
        )
        db.session.add_all([c_override, c_bad])
        db.session.commit()

        assert c_override.effective_max_users == 50
        assert c_override.effective_max_pets == 500
        with pytest.raises(Exception):
            check_pet_quota(c_override, 500)

        bad_id = c_bad.id
        vip_id = c_override.id

    # Run CLI command sync-plan-limits
    res = runner.invoke(args=['sync-plan-limits'])
    assert res.exit_code == 0
    assert 'Broken Enterprise' in res.output

    with app.app_context():
        fixed = db.session.get(Clinic, bad_id)
        vip = db.session.get(Clinic, vip_id)
        assert fixed.max_users is None
        assert fixed.max_pets is None
        assert fixed.effective_max_users == 100
        assert fixed.effective_max_pets == 100000
        # VIP deliberate higher override is preserved!
        assert vip.max_users == 50
        assert vip.max_pets == 500

        # apply_clinic_plan clears overrides
        apply_clinic_plan(vip, 'Professional')
        assert vip.max_users is None
        assert vip.effective_max_users == 10


def test_migration_l3m4n5o6p7q8_clears_stale_defaults_only(app):
    from importlib import import_module
    from sqlalchemy import create_engine, text

    mig = import_module('migrations.versions.l3m4n5o6p7q8_plan_limits_nullable_overrides')
    eng = create_engine('sqlite:///:memory:')
    with eng.begin() as conn:
        conn.execute(text(
            'CREATE TABLE clinics (id INTEGER PRIMARY KEY, subscription_plan VARCHAR(30) NOT NULL, '
            'max_pets INTEGER NOT NULL, max_users INTEGER NOT NULL)'
        ))
        conn.execute(text(
            "INSERT INTO clinics (id, subscription_plan, max_pets, max_users) VALUES "
            "(1, 'Enterprise', 100, 3), "
            "(2, 'Starter', 500, 50)"
        ))

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    with eng.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            mig.upgrade()

    with eng.begin() as conn:
        rows = {r[0]: (r[1], r[2]) for r in conn.execute(text('SELECT id, max_pets, max_users FROM clinics')).fetchall()}
        assert rows[1] == (None, None)
        assert rows[2] == (500, 50)
