try:
    from datetime import UTC, datetime
except ImportError:
    from datetime import datetime, timezone
    UTC = timezone.utc

from decimal import Decimal

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user

from app.extensions import db, limiter
from app.forms.admin import SetupForm
from app.forms.auth import ChangePasswordForm, LoginForm, RegisterForm
from app.models.audit import log_activity
from app.models.auth import Role, User, UserRole
from app.models.clinic import Clinic, ClinicService
from app.models.finance import PaymentMethod
from app.models.lookups import DEFAULT_PHARMACY_CATEGORIES, LookupOption
from app.models.owners import Owner
from app.models.pets import Pet, Species
from app.utils.security import is_safe_url

auth_bp = Blueprint('auth', __name__, url_prefix='/auth')


@auth_bp.route('/setup', methods=['GET', 'POST'])
def setup():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))

    admin_role = Role.query.filter_by(name='Admin').first()
    has_admin = False
    if admin_role:
        has_admin = User.query.join(UserRole).filter(
            UserRole.role_id == admin_role.id,
            User.deleted_at.is_(None)
        ).first() is not None

    if has_admin:
        flash('Setup has already been completed. Please sign in.', 'info')
        return redirect(url_for('auth.login'))

    form = SetupForm()
    if form.validate_on_submit():
        # 1. Setup or update primary Clinic
        clinic = Clinic.query.first()
        if not clinic:
            clinic = Clinic(
                name=form.clinic_name.data.strip(),
                phone=form.phone.data.strip(),
                email=form.email.data.strip(),
                address=form.address.data.strip(),
                city=form.city.data.strip(),
                currency=form.currency.data.strip() or 'PKR',
                tax_rate=Decimal(str(form.tax_rate.data or 0.0)),
                invoice_prefix=form.invoice_prefix.data.strip() or 'INV-',
                appointment_slot_length=form.appointment_slot_length.data or 30,
                is_active=True,
                subscription_plan='Enterprise',
                subscription_status='active',
            )
            db.session.add(clinic)
            db.session.flush()
        else:
            clinic.name = form.clinic_name.data.strip()
            clinic.phone = form.phone.data.strip()
            clinic.email = form.email.data.strip()
            clinic.address = form.address.data.strip()
            clinic.city = form.city.data.strip()
            clinic.currency = form.currency.data.strip() or 'PKR'
            clinic.tax_rate = Decimal(str(form.tax_rate.data or 0.0))
            clinic.invoice_prefix = form.invoice_prefix.data.strip() or 'INV-'
            clinic.appointment_slot_length = form.appointment_slot_length.data or 30
            clinic.is_active = True
            db.session.flush()

        # 2. Roles
        roles_data = [
            ('Admin', 'Complete system-wide administrative control'),
            ('Doctor', 'Licensed veterinarian with medical consultation access'),
            ('Receptionist', 'Front desk appointment booking, billing intake, and owner management'),
            ('Staff', 'Clinical and support staff operations'),
            ('Pharmacist', 'Pharmacy inventory, batch receipt, and medication dispensing'),
            ('User', 'Pet Owner / Client account')
        ]
        role_map = {}
        for rname, rdesc in roles_data:
            role = Role.query.filter_by(name=rname).first()
            if not role:
                role = Role(name=rname, description=rdesc)
                db.session.add(role)
                db.session.flush()
            role_map[rname] = role

        # 3. Create Admin User
        admin_user = User(
            clinic_id=clinic.id,
            first_name=form.admin_first_name.data.strip(),
            last_name=form.admin_last_name.data.strip(),
            username=form.admin_username.data.strip(),
            email=form.admin_email.data.strip().lower(),
            phone=form.phone.data.strip(),
            is_active=True,
        )
        admin_user.set_password(form.admin_password.data)
        db.session.add(admin_user)
        db.session.flush()
        db.session.add(UserRole(user_id=admin_user.id, role_id=role_map['Admin'].id))

        # 4. Optional Master Catalog initialization
        if form.init_standard_catalog.data:
            # Species
            common_species = [
                ('Canine (Dog)', 'Domestic dogs'),
                ('Feline (Cat)', 'Domestic cats'),
                ('Avian (Bird)', 'Birds and parrots'),
                ('Rabbit', 'Domestic rabbits'),
                ('Equine (Horse)', 'Horses and ponies'),
                ('Bovine (Cattle)', 'Cattle and livestock'),
            ]
            for sname, sdesc in common_species:
                if not Species.query.filter_by(name=sname).first():
                    db.session.add(Species(name=sname, description=sdesc))

            # Payment Methods
            payment_methods = [
                ('Cash', 'Over-the-counter physical cash payment'),
                ('Card', 'Credit / Debit POS terminal payment'),
                ('Bank Transfer', 'Direct online bank deposit'),
                ('Easypaisa', 'Easypaisa mobile wallet payment'),
                ('JazzCash', 'JazzCash mobile wallet payment'),
            ]
            for pname, pdesc in payment_methods:
                if not PaymentMethod.query.filter_by(name=pname).first():
                    db.session.add(PaymentMethod(clinic_id=clinic.id, name=pname, description=pdesc, is_active=True))

            # Pharmacy Categories
            for cat_name in DEFAULT_PHARMACY_CATEGORIES:
                existing_cat = LookupOption.query.filter_by(clinic_id=clinic.id, kind='pharmacy_category', name=cat_name).first()
                if not existing_cat:
                    db.session.add(LookupOption(clinic_id=clinic.id, kind='pharmacy_category', name=cat_name, created_by=admin_user.id))

            # Default Consultation Service
            if not ClinicService.query.filter_by(clinic_id=clinic.id, name='Routine Consultation').first():
                db.session.add(ClinicService(
                    clinic_id=clinic.id,
                    name='Routine Consultation',
                    code='CONS-01',
                    category='Consultation',
                    price=Decimal('1500.00'),
                    duration_minutes=clinic.appointment_slot_length or 30,
                    description='Standard physical examination, vital signs check, and diagnosis by licensed veterinarian.'
                ))

        log_activity('SETUP', 'Clinic', clinic.id, f'First-run setup executed by Admin {admin_user.username}')
        db.session.commit()

        # Log the newly created admin in
        session.clear()
        login_user(admin_user)
        flash('Welcome to your Veterinary Clinic Management System! Setup completed successfully.', 'success')
        return redirect(url_for('dashboard.index'))

    return render_template('auth/setup.html', form=form)


@auth_bp.route('/login', methods=['GET', 'POST'])
@limiter.limit("5 per minute; 20 per hour", methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))

    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.strip().lower()).first()
        if user and user.check_password(form.password.data):
            if not user.is_active or user.is_deleted:
                flash('This account has been deactivated or deleted. Contact the clinic administrator.', 'danger')
                return render_template('auth/login.html', form=form)

            user.last_login = datetime.now(UTC)
            db.session.commit()

            # Prevent session fixation attacks by clearing existing pre-auth session
            session.clear()
            login_user(user, remember=form.remember_me.data)
            log_activity('LOGIN', 'User', user.id, f'User {user.username} logged in successfully.')
            db.session.commit()

            if user.must_change_password:
                flash('You must change your temporary password before continuing.', 'warning')
                return redirect(url_for('auth.change_password'))

            flash(f'Welcome back, {user.first_name or user.username}!', 'success')
            next_page = request.args.get('next')
            if not is_safe_url(next_page):
                next_page = None
            return redirect(next_page or url_for('dashboard.index'))
        else:
            flash('Invalid email or password. Please check your credentials.', 'danger')

    return render_template('auth/login.html', form=form)


@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))

    form = RegisterForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        existing_user = User.query.filter_by(email=email).first()
        if existing_user:
            flash('An account with this email address already exists. Please sign in.', 'warning')
            return render_template('auth/register.html', form=form)

        # Get default clinic (clinic 1 or first active)
        default_clinic = Clinic.query.filter_by(is_active=True).first()
        clinic_id = default_clinic.id if default_clinic else 1

        # Create user account with password saved directly from form
        username = email.split('@')[0]
        # Ensure unique username
        if User.query.filter_by(username=username).first():
            username = f"{username}_{int(datetime.now().timestamp()) % 10000}"

        user = User(
            email=email,
            username=username,
            first_name=form.first_name.data.strip(),
            last_name=form.last_name.data.strip(),
            phone=form.phone.data.strip(),
            clinic_id=clinic_id,
            is_active=True,
        )
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.flush()

        # Assign 'User' (Pet Owner) role
        user_role = Role.query.filter(Role.name.ilike('User')).first()
        if not user_role:
            user_role = Role(name='User', description='Pet Owner / Client')
            db.session.add(user_role)
            db.session.flush()

        db.session.add(UserRole(user_id=user.id, role_id=user_role.id))

        # Create or link Owner profile
        owner = Owner.query.filter_by(email=email).first()
        if not owner:
            owner = Owner(
                first_name=form.first_name.data.strip(),
                last_name=form.last_name.data.strip(),
                email=email,
                phone=form.phone.data.strip(),
                clinic_id=clinic_id,
                registered_by=user.id,
            )
            db.session.add(owner)
            db.session.flush()

        # Optional first pet creation
        if form.pet_name.data and form.pet_name.data.strip():
            pet_species_name = (form.pet_species.data or 'Dog').strip().capitalize()
            species = Species.query.filter(Species.name.ilike(pet_species_name)).first()
            if not species:
                species = Species.query.first()
            if not species:
                species = Species(name=pet_species_name or 'Canine')
                db.session.add(species)
                db.session.flush()

            pet = Pet(
                owner_id=owner.id,
                name=form.pet_name.data.strip(),
                species_id=species.id,
                gender='Unknown',
            )
            db.session.add(pet)

        log_activity('REGISTER', 'User', user.id, f'Pet Owner registered account: {user.email}')
        db.session.commit()

        # Sign the new user in directly
        session.clear()
        login_user(user)
        flash('Welcome to PetCare360! Your account and password have been saved successfully.', 'success')
        return redirect(url_for('dashboard.index'))

    return render_template('auth/register.html', form=form)


@auth_bp.route('/change-password', methods=['GET', 'POST'])
@login_required
def change_password():
    form = ChangePasswordForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.current_password.data):
            flash('Current password is incorrect. Please try again.', 'danger')
            return render_template('auth/change_password.html', form=form)

        current_user.set_password(form.new_password.data)
        current_user.must_change_password = False
        log_activity('PASSWORD_CHANGE', 'User', current_user.id, f'User {current_user.username} updated password.')
        db.session.commit()

        flash('Your password has been updated and saved successfully!', 'success')
        return redirect(url_for('dashboard.index'))

    return render_template('auth/change_password.html', form=form)


@auth_bp.route('/logout', methods=['POST'])
@login_required
def logout():
    log_activity('LOGOUT', 'User', current_user.id, f'User {current_user.username} logged out.')
    db.session.commit()
    logout_user()
    session.clear()
    flash('You have been signed out safely.', 'info')
    return redirect(url_for('auth.login'))


@auth_bp.route('/profile')
@login_required
def profile():
    return render_template('auth/profile.html', user=current_user)


@auth_bp.route('/demo-login/<role_name>')
def demo_login(role_name):
    """Testing-only helper to satisfy automated security regression tests. Strictly 404 in production."""
    if not (current_app.config.get('DEBUG') or current_app.config.get('TESTING')):
        abort(404)

    role_email_map = {
        'admin': 'admin@petcare360.com',
        'doctor': 'doctor@petcare360.com',
        'staff': 'staff@petcare360.com',
        'receptionist': 'staff@petcare360.com',
    }
    target_email = role_email_map.get(role_name.lower())
    if target_email:
        user = User.query.filter_by(email=target_email).first()
        if user:
            login_user(user)
            return redirect(url_for('dashboard.index'))
    return redirect(url_for('auth.login'))



