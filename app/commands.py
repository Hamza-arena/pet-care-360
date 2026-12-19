import os
import click
from flask.cli import with_appcontext

from app.extensions import db
from app.models.auth import Role, User, UserRole
from app.services.geocoding import build_geocoding_service


@click.command('create-admin')
@click.option('--email', prompt='Email', help='Admin email address')
@click.option('--username', prompt='Username', help='Admin username')
@click.option('--first-name', prompt='First Name', default='System', help='First name')
@click.option('--last-name', prompt='Last Name', default='Admin', help='Last name')
@click.option('--password', prompt='Password', hide_input=True, confirmation_prompt=True, help='Admin password')
@with_appcontext
def create_admin_command(email, username, first_name, last_name, password):
    """Create or update an administrative user via CLI."""
    email = email.strip().lower()
    username = username.strip()

    admin_role = Role.query.filter_by(name='Admin').first()
    if not admin_role:
        admin_role = Role(name='Admin', description='Complete system-wide administrative control')
        db.session.add(admin_role)
        db.session.commit()

    from app.models.clinic import Clinic

    clinic = Clinic.query.first()
    if not clinic:
        clinic = Clinic(
            name="Veterinary Clinic",
            currency="PKR",
            tax_rate=16.00,
            appointment_slot_length=30
        )
        db.session.add(clinic)
        db.session.flush()

    user = User.query.filter((User.email == email) | (User.username == username)).first()
    if user:
        click.echo(f"User with email '{email}' or username '{username}' already exists. Updating credentials.")
        user.email = email
        user.username = username
        user.first_name = first_name
        user.last_name = last_name
        user.set_password(password)
        user.clinic_id = clinic.id
        user.is_active = True
        user.is_deleted = False
    else:
        user = User(
            email=email,
            username=username,
            first_name=first_name,
            last_name=last_name,
            clinic_id=clinic.id,
            is_active=True
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

    existing_ur = UserRole.query.filter_by(user_id=user.id, role_id=admin_role.id).first()
    if not existing_ur:
        ur = UserRole(user_id=user.id, role_id=admin_role.id)
        db.session.add(ur)

    db.session.commit()
    click.echo(f"Admin account '{email}' configured successfully.")


@click.command('seed-demo')
@with_appcontext
def seed_demo_command():
    """Seed the database with sample clinical demo data."""
    from seed import seed_database
    seed_database()
    click.echo("Demo data seeding completed.")


@click.command('seed-if-empty')
@with_appcontext
def seed_if_empty_command():
    """Seed initial clinic, doctors, services, and accounts only when the database has 0 users."""
    if db.session.query(User.id).filter(User.deleted_at.is_(None)).first():
        click.echo("Database already initialized; skipping seed-if-empty.")
        return
    from seed import seed_database
    seed_database()
    click.echo("Initial clinic data seeded successfully.")


@click.command('ensure-superadmin')
@with_appcontext
def ensure_superadmin_command():
    """Idempotently create or update a SuperAdmin user from SUPERADMIN_EMAIL / SUPERADMIN_PASSWORD env vars."""
    email = (os.environ.get('SUPERADMIN_EMAIL') or '').strip().lower()
    password = (os.environ.get('SUPERADMIN_PASSWORD') or '').strip()
    if not email or not password:
        click.echo("SUPERADMIN_EMAIL / SUPERADMIN_PASSWORD not set; skipping ensure-superadmin.")
        return

    from app.models.clinic import Clinic
    clinic = Clinic.query.filter_by(deleted_at=None).first()
    if not clinic:
        clinic = Clinic(name="PetCare360 HQ", currency="PKR", is_active=True, subscription_status='active', subscription_plan='Enterprise')
        db.session.add(clinic)
        db.session.flush()

    role_objs = {}
    for rname, rdesc in (
        ('SuperAdmin', 'Global platform SuperAdmin'),
        ('Admin', 'Clinic administrator'),
    ):
        r = Role.query.filter(Role.name.ilike(rname)).first()
        if not r:
            r = Role(name=rname, description=rdesc)
            db.session.add(r)
            db.session.flush()
        role_objs[rname] = r

    user = User.query.filter(User.email == email).first()
    if not user:
        base_uname = email.split('@')[0][:40] or 'superadmin'
        uname = base_uname
        if User.query.filter_by(username=uname).first():
            uname = f"{base_uname}_sa"
        user = User(
            clinic_id=clinic.id,
            email=email,
            username=uname,
            first_name='Super',
            last_name='Admin',
            is_active=True,
            must_change_password=False,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.flush()
    else:
        user.is_active = True
        user.deleted_at = None
        user.must_change_password = False
        user.set_password(password)

    for rname, r in role_objs.items():
        if not UserRole.query.filter_by(user_id=user.id, role_id=r.id).first():
            db.session.add(UserRole(user_id=user.id, role_id=r.id))

    db.session.commit()
    click.echo(f"SuperAdmin '{email}' ensured successfully.")


@click.command('run-jobs')
@with_appcontext
def run_jobs_command():
    """Execute all scheduled background jobs (appointment reminders, low stock, vaccinations)."""
    from app.services.jobs import run_all_scheduled_jobs
    summary = run_all_scheduled_jobs()
    click.echo(f"Executed all scheduled jobs: {summary}")


@click.command('send-reminders')
@click.option('--job', type=click.Choice(['appointments', 'vaccinations', 'overdue', 'all']), default='all')
@with_appcontext
def send_reminders_command(job):
    """Dispatch scheduled reminders for appointments, vaccinations, or overdue invoices."""
    from app.services.jobs import (
        process_appointment_reminders,
        process_overdue_invoice_reminders,
        process_vaccination_reminders,
    )
    if job in ('appointments', 'all'):
        count = process_appointment_reminders()
        click.echo(f"Appointment reminders dispatched: {count}")
    if job in ('vaccinations', 'all'):
        count = process_vaccination_reminders()
        click.echo(f"Vaccination reminders dispatched: {count}")
    if job in ('overdue', 'all'):
        count = process_overdue_invoice_reminders()
        click.echo(f"Overdue invoice reminders dispatched: {count}")


@click.command('check-inventory-alerts')
@with_appcontext
def check_inventory_alerts_command():
    """Identify low inventory medicines and dispatch digest alerts to clinic admins."""
    from app.services.jobs import process_low_stock_alerts
    alerts = process_low_stock_alerts()
    click.echo(f"Low-stock alert digests dispatched: {alerts}")


@click.command('sync-plan-limits')
@click.option('--clinic-id', type=int, default=None, help='Sync only a specific clinic ID')
@with_appcontext
def sync_plan_limits_command(clinic_id):
    """Clear stale quota overrides on clinics so limits match their subscription plan."""
    from app.models.clinic import Clinic
    from app.utils.plans import get_plan_spec

    query = Clinic.query
    if clinic_id is not None:
        query = query.filter(Clinic.id == clinic_id)
    clinics = query.all()
    fixed = 0
    for clinic in clinics:
        spec = get_plan_spec(clinic.subscription_plan)
        changed = False
        if clinic.max_pets is not None and clinic.max_pets in (100, spec['max_pets']):
            clinic.max_pets = None
            changed = True
        if clinic.max_users is not None and clinic.max_users in (3, spec['max_users']):
            clinic.max_users = None
            changed = True
        if changed:
            fixed += 1
            click.echo(
                f"Fixed Clinic #{clinic.id} ({clinic.name}): "
                f"plan={clinic.subscription_plan} -> {clinic.effective_max_users} staff / {clinic.effective_max_pets} pets"
            )
    if fixed:
        db.session.commit()
    click.echo(f"Synced plan limits: {fixed} clinic(s) updated out of {len(clinics)} checked.")


@click.command('geocode-clinics')
@click.option('--limit', default=None, type=int, help='Max clinics to geocode')
@with_appcontext
def geocode_clinics_command(limit):
    """Fill missing clinic latitude/longitude from address via Nominatim.

    Rate-limited inside the geocoding service (1 req/sec). Clinics
    without an address are skipped; each clinic is committed on its
    own so one failure does not roll back the rest.
    """
    from app.models.clinic import Clinic

    query = Clinic.query.filter(
        Clinic.deleted_at.is_(None),
        Clinic.is_active.is_(True),
        (Clinic.latitude.is_(None)) | (Clinic.longitude.is_(None)),
    ).order_by(Clinic.id.asc())
    if limit:
        query = query.limit(limit)
    clinics = query.all()
    if not clinics:
        click.echo("All clinics already geocoded.")
        return

    svc = build_geocoding_service()
    click.echo(f"Geocoding {len(clinics)} clinic(s)...")
    ok = fail = 0
    for clinic in clinics:
        if not (clinic.address and clinic.address.strip()):
            click.echo(f"  ! Clinic {clinic.id} ({clinic.name}) has no address - skipping")
            fail += 1
            continue
        address = ", ".join(
            part.strip() for part in (clinic.address, clinic.city, "Pakistan")
            if part and part.strip()
        )
        result = svc.geocode(address)
        if result:
            clinic.latitude, clinic.longitude = result
            db.session.commit()
            ok += 1
            click.echo(f"  OK {clinic.name} -> ({result[0]:.4f}, {result[1]:.4f})")
        else:
            db.session.rollback()
            fail += 1
            click.echo(f"  X {clinic.name} - geocode failed")
    click.echo(f"Done: {ok} geocoded, {fail} failed.")


def register_commands(app):
    app.cli.add_command(create_admin_command)
    app.cli.add_command(seed_demo_command)
    app.cli.add_command(seed_if_empty_command)
    app.cli.add_command(ensure_superadmin_command)
    app.cli.add_command(run_jobs_command)
    app.cli.add_command(send_reminders_command)
    app.cli.add_command(check_inventory_alerts_command)
    app.cli.add_command(sync_plan_limits_command)
    app.cli.add_command(geocode_clinics_command)
