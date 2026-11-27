import secrets
import string
from decimal import Decimal
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.forms.admin import (
    ClinicServiceForm,
    ClinicSettingsForm,
    DoctorScheduleForm,
    PaymentMethodForm,
    StaffMemberForm,
    VeterinarianForm,
)
from app.models import (
    Appointment,
    AuditLog,
    Clinic,
    ClinicService,
    Department,
    DoctorSchedule,
    Invoice,
    MedicalRecord,
    Medicine,
    Owner,
    PaymentMethod,
    Pet,
    Role,
    Room,
    StaffProfile,
    User,
    UserRole,
    log_activity,
)
from app.utils.decorators import admin_required
from app.utils.staff import weekday_name
from app.utils.tenant import get_current_clinic, get_current_tenant_id
from app.utils.uploads import validate_and_save_upload

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')


@admin_bp.route('/recycle-bin')
@login_required
@admin_required
def recycle_bin():
    tab = request.args.get('tab', 'pets')

    counts = {
        'pets': Pet.query_deleted().count(),
        'owners': Owner.query_deleted().count(),
        'appointments': Appointment.query_deleted().count(),
        'invoices': Invoice.query_deleted().count(),
        'medicines': Medicine.query_deleted().count(),
        'records': MedicalRecord.query_deleted().count()
    }

    if tab == 'owners':
        items = Owner.query_deleted().order_by(Owner.deleted_at.desc()).all()
    elif tab == 'appointments':
        items = Appointment.query_deleted().order_by(Appointment.deleted_at.desc()).all()
    elif tab == 'invoices':
        items = Invoice.query_deleted().order_by(Invoice.deleted_at.desc()).all()
    elif tab == 'medicines':
        items = Medicine.query_deleted().order_by(Medicine.deleted_at.desc()).all()
    elif tab == 'records':
        items = MedicalRecord.query_deleted().order_by(MedicalRecord.deleted_at.desc()).all()
    else:
        tab = 'pets'
        items = Pet.query_deleted().order_by(Pet.deleted_at.desc()).all()

    # Preload deleter usernames
    deleter_ids = {item.deleted_by for item in items if item.deleted_by}
    deleters = {u.id: u.username for u in User.query.filter(User.id.in_(deleter_ids)).all()} if deleter_ids else {}

    return render_template(
        'admin/recycle_bin.html',
        items=items,
        counts=counts,
        current_tab=tab,
        deleters=deleters
    )


@admin_bp.route('/recycle-bin/restore/<model_name>/<int:id>', methods=['POST'])
@login_required
@admin_required
def restore_item(model_name, id):
    model_map = {
        'pet': Pet,
        'owner': Owner,
        'appointment': Appointment,
        'invoice': Invoice,
        'medicine': Medicine,
        'medical_record': MedicalRecord
    }
    model_cls = model_map.get(model_name.lower())
    if not model_cls:
        flash('Invalid entity type for restoration.', 'danger')
        return redirect(url_for('admin.recycle_bin'))

    item = model_cls.query_deleted().filter_by(id=id).first_or_404()
    item_label = getattr(item, 'name', None) or getattr(item, 'full_name', None) or getattr(item, 'invoice_number', f"#{item.id}")
    item.restore()
    log_activity('RESTORE', model_cls.__name__, item.id, f'Admin {current_user.username} restored {model_name} {item_label}')
    db.session.commit()

    flash(f'{model_name.replace("_", " ").title()} "{item_label}" restored successfully and returned to active queries!', 'success')
    return redirect(url_for('admin.recycle_bin', tab=model_name if model_name != 'medical_record' else 'records'))


@admin_bp.route('/recycle-bin/purge/<model_name>/<int:id>', methods=['POST'])
@login_required
@admin_required
def hard_delete_item(model_name, id):
    model_map = {
        'pet': Pet,
        'owner': Owner,
        'appointment': Appointment,
        'invoice': Invoice,
        'medicine': Medicine,
        'medical_record': MedicalRecord
    }
    model_cls = model_map.get(model_name.lower())
    if not model_cls:
        flash('Invalid entity type.', 'danger')
        return redirect(url_for('admin.recycle_bin'))

    item = model_cls.query_deleted().filter_by(id=id).first_or_404()
    item_label = getattr(item, 'name', None) or getattr(item, 'full_name', None) or f"#{item.id}"

    log_activity('PURGE', model_cls.__name__, item.id, f'Permanently deleted {model_name} {item_label}')
    db.session.delete(item)
    db.session.commit()

    flash(f'Permanently purged {model_name} "{item_label}" from the database.', 'info')
    return redirect(url_for('admin.recycle_bin', tab=model_name if model_name != 'medical_record' else 'records'))


@admin_bp.route('/audit-logs')
@login_required
@admin_required
def audit_logs():
    page = request.args.get('page', 1, type=int)
    action_filter = request.args.get('action', '')

    query = AuditLog.query
    if action_filter:
        query = query.filter_by(action=action_filter)

    pagination = query.order_by(AuditLog.created_at.desc()).paginate(page=page, per_page=20, error_out=False)
    actions = ['CREATE', 'UPDATE', 'DELETE', 'RESTORE', 'VOID', 'LOGIN', 'LOGOUT', 'PURGE']

    return render_template(
        'admin/audit_logs.html',
        pagination=pagination,
        actions=actions,
        selected_action=action_filter
    )


@admin_bp.route('/vets')
@login_required
@admin_required
def vets_list():
    search_q = request.args.get('q', '').strip()
    status_filter = request.args.get('status', '')

    doctor_role = Role.query.filter_by(name='Doctor').first()
    if not doctor_role:
        vets = []
    else:
        query = User.query.join(UserRole).filter(
            UserRole.role_id == doctor_role.id,
            User.deleted_at.is_(None)
        )
        if search_q:
            query = query.filter(
                (User.first_name.ilike(f'%{search_q}%')) |
                (User.last_name.ilike(f'%{search_q}%')) |
                (User.username.ilike(f'%{search_q}%'))
            )
        if status_filter == 'active':
            query = query.filter(User.is_active == True)
        elif status_filter == 'inactive':
            query = query.filter(User.is_active == False)
        vets = query.order_by(User.first_name).all()

    clinic = get_current_clinic()
    currency = clinic.currency if clinic and getattr(clinic, 'currency', None) else 'PKR'
    return render_template(
        'admin/vets.html',
        vets=vets,
        search_q=search_q,
        status_filter=status_filter,
        currency=currency
    )


@admin_bp.route('/vets/new', methods=['GET', 'POST'])
@login_required
@admin_required
def create_vet():
    form = VeterinarianForm()
    if form.validate_on_submit():
        if not form.password.data:
            flash('Password is required when creating a new veterinarian account.', 'danger')
            clinic = get_current_clinic()
            currency = clinic.currency if clinic and getattr(clinic, 'currency', None) else 'PKR'
            return render_template('admin/vet_form.html', form=form, title='Add New Veterinarian', vet=None, currency=currency)

        email = form.email.data.strip().lower()
        if User.query.filter_by(email=email).first():
            flash('A user with this email already exists.', 'warning')
            clinic = get_current_clinic()
            currency = clinic.currency if clinic and getattr(clinic, 'currency', None) else 'PKR'
            return render_template('admin/vet_form.html', form=form, title='Add New Veterinarian', vet=None, currency=currency)

        username = form.username.data.strip()
        if User.query.filter_by(username=username).first():
            flash('A user with this username already exists.', 'warning')
            clinic = get_current_clinic()
            currency = clinic.currency if clinic and getattr(clinic, 'currency', None) else 'PKR'
            return render_template('admin/vet_form.html', form=form, title='Add New Veterinarian', vet=None, currency=currency)

        clinic = get_current_clinic()
        clinic_id = clinic.id if clinic else None

        user = User(
            clinic_id=clinic_id,
            first_name=form.first_name.data.strip(),
            last_name=form.last_name.data.strip(),
            email=email,
            phone=form.phone.data.strip(),
            username=username,
            is_active=True
        )
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.flush()

        doc_role = Role.query.filter_by(name='Doctor').first()
        if not doc_role:
            doc_role = Role(name='Doctor', description='Licensed veterinarian')
            db.session.add(doc_role)
            db.session.flush()
        db.session.add(UserRole(user_id=user.id, role_id=doc_role.id))

        photo_filename = None
        if form.photo.data:
            upload_dir = Path(current_app.root_path) / 'static' / 'uploads' / 'staff'
            photo_filename = validate_and_save_upload(form.photo.data, upload_dir)

        profile = StaffProfile(
            user_id=user.id,
            specialization=form.specialization.data.strip() if form.specialization.data else None,
            qualification=form.qualification.data.strip() if form.qualification.data else None,
            license_number=form.license_number.data.strip() if form.license_number.data else None,
            consultation_fee=form.consultation_fee.data or Decimal('0.00'),
            experience_years=form.experience_years.data or 0,
            bio=form.bio.data.strip() if form.bio.data else None,
            photo_filename=photo_filename
        )
        db.session.add(profile)
        log_activity('CREATE', 'User', user.id, f'Added veterinarian Dr. {user.first_name} {user.last_name}')
        db.session.commit()

        flash(f'Veterinarian Dr. {user.first_name} {user.last_name} created successfully.', 'success')
        return redirect(url_for('admin.vets_list'))

    clinic = get_current_clinic()
    currency = clinic.currency if clinic and getattr(clinic, 'currency', None) else 'PKR'
    return render_template('admin/vet_form.html', form=form, title='Add New Veterinarian', vet=None, currency=currency)


@admin_bp.route('/vets/<int:id>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def edit_vet(id):
    vet = db.session.get(User, id)
    if not vet or vet.is_deleted:
        flash('Veterinarian not found.', 'danger')
        return redirect(url_for('admin.vets_list'))

    profile = vet.staff_profile
    form = VeterinarianForm(obj=vet)
    if request.method == 'GET' and profile:
        form.specialization.data = profile.specialization
        form.qualification.data = profile.qualification
        form.license_number.data = profile.license_number
        form.consultation_fee.data = profile.consultation_fee
        form.experience_years.data = profile.experience_years
        form.bio.data = profile.bio

    if form.validate_on_submit():
        vet.first_name = form.first_name.data.strip()
        vet.last_name = form.last_name.data.strip()
        vet.email = form.email.data.strip().lower()
        vet.phone = form.phone.data.strip()
        vet.username = form.username.data.strip()

        if form.password.data and form.password.data.strip():
            vet.set_password(form.password.data)

        if not profile:
            profile = StaffProfile(user_id=vet.id)
            db.session.add(profile)

        profile.specialization = form.specialization.data.strip() if form.specialization.data else None
        profile.qualification = form.qualification.data.strip() if form.qualification.data else None
        profile.license_number = form.license_number.data.strip() if form.license_number.data else None
        profile.consultation_fee = form.consultation_fee.data or Decimal('0.00')
        profile.experience_years = form.experience_years.data or 0
        profile.bio = form.bio.data.strip() if form.bio.data else None

        if form.photo.data:
            upload_dir = Path(current_app.root_path) / 'static' / 'uploads' / 'staff'
            saved_name = validate_and_save_upload(form.photo.data, upload_dir)
            profile.photo_filename = saved_name

        log_activity('UPDATE', 'User', vet.id, f'Updated veterinarian Dr. {vet.first_name} {vet.last_name}')
        db.session.commit()

        flash(f'Veterinarian Dr. {vet.first_name} {vet.last_name} updated successfully.', 'success')
        return redirect(url_for('admin.vets_list'))

    clinic = get_current_clinic()
    currency = clinic.currency if clinic and getattr(clinic, 'currency', None) else 'PKR'
    return render_template('admin/vet_form.html', form=form, title=f'Edit Dr. {vet.first_name} {vet.last_name}', vet=vet, currency=currency)


@admin_bp.route('/vets/<int:id>/toggle', methods=['POST'])
@login_required
@admin_required
def toggle_vet(id):
    vet = db.session.get(User, id)
    if not vet or vet.is_deleted:
        flash('Veterinarian not found.', 'danger')
        return redirect(url_for('admin.vets_list'))

    vet.is_active = not vet.is_active
    db.session.commit()
    status = 'activated' if vet.is_active else 'deactivated'
    flash(f'Dr. {vet.first_name} {vet.last_name} has been {status}. Past consultation history is fully preserved.', 'info')
    return redirect(url_for('admin.vets_list'))


def _staff_roles():
    """Return existing clinic staff roles (excludes pet-owner User and SuperAdmin)."""
    return (
        Role.query
        .filter(Role.deleted_at.is_(None), ~Role.name.in_(['User', 'SuperAdmin']))
        .order_by(Role.name)
        .all()
    )


def _generate_temp_password(length: int = 12) -> str:
    """Generate a strong random temporary password."""
    alphabet = string.ascii_letters + string.digits + '!@#$%'
    chars = [
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.digits),
        secrets.choice('!@#$%'),
    ] + [secrets.choice(alphabet) for _ in range(max(4, length - 4))]
    secrets.SystemRandom().shuffle(chars)
    return ''.join(chars)


def _generate_employee_id(clinic_id: int) -> str:
    """Generate a unique, per-clinic sequential employee ID."""
    count = (
        db.session.query(StaffProfile.id)
        .join(User, StaffProfile.user_id == User.id)
        .filter(User.clinic_id == clinic_id)
        .count()
    )
    seq = count + 1
    while True:
        candidate = f'EMP-{clinic_id}-{seq:04d}'
        if not StaffProfile.query.filter_by(employee_id=candidate).first():
            return candidate
        seq += 1


def _count_active_admins(clinic_id: int, exclude_user_id: int | None = None) -> int:
    """Count active, non-deleted Admin users for the given clinic."""
    query = (
        User.query
        .join(UserRole, User.id == UserRole.user_id)
        .join(Role, UserRole.role_id == Role.id)
        .filter(
            User.clinic_id == clinic_id,
            User.deleted_at.is_(None),
            User.is_active.is_(True),
            Role.name == 'Admin',
        )
    )
    if exclude_user_id is not None:
        query = query.filter(User.id != exclude_user_id)
    return query.count()


@admin_bp.route('/staff')
@login_required
@admin_required
def staff():
    clinic_id = get_current_tenant_id()
    search_q = request.args.get('q', '').strip()
    selected_role = request.args.get('role', '')

    query = User.query.filter(User.deleted_at.is_(None), User.clinic_id == clinic_id)

    if search_q:
        query = query.filter(
            (User.first_name.ilike(f'%{search_q}%')) |
            (User.last_name.ilike(f'%{search_q}%')) |
            (User.username.ilike(f'%{search_q}%')) |
            (User.email.ilike(f'%{search_q}%'))
        )
    if selected_role in ('inactive', 'Inactive'):
        query = query.filter(User.is_active.is_(False))
    elif selected_role == 'Doctors':
        query = query.join(UserRole).join(Role).filter(Role.name == 'Doctor')
    elif selected_role == 'Front desk':
        query = query.join(UserRole).join(Role).filter(Role.name.in_(['Receptionist', 'Staff', 'Pharmacist']))
    elif selected_role == 'Admins':
        query = query.join(UserRole).join(Role).filter(Role.name == 'Admin')
    elif selected_role:
        query = query.join(UserRole).join(Role).filter(Role.name == selected_role)

    staff_members = query.order_by(User.first_name).all()
    all_roles = _staff_roles()
    schedules = (
        DoctorSchedule.query
        .join(User, DoctorSchedule.doctor_id == User.id)
        .filter(
            DoctorSchedule.clinic_id == clinic_id,
            DoctorSchedule.deleted_at.is_(None),
            User.deleted_at.is_(None),
        )
        .order_by(DoctorSchedule.day_of_week, DoctorSchedule.start_time)
        .all()
    )
    return render_template(
        'admin/staff.html',
        staff_members=staff_members,
        all_roles=all_roles,
        schedules=schedules,
        search_q=search_q,
        selected_role=selected_role
    )


@admin_bp.route('/staff/new', methods=['GET', 'POST'])
@login_required
@admin_required
def create_staff():
    clinic_id = get_current_tenant_id()
    clinic = get_current_clinic()
    roles = _staff_roles()
    form = StaffMemberForm()
    form.clinic_id.data = str(clinic_id or '')
    form.role_id.choices = [(r.id, r.name) for r in roles]

    if form.validate_on_submit():
        active_users_count = User.query.filter(
            User.clinic_id == clinic_id,
            User.deleted_at.is_(None),
            User.is_active.is_(True),
        ).count()
        if clinic and not clinic.can_add_user(active_users_count):
            flash(
                f'Plan limit reached: your {clinic.subscription_plan} plan permits up to {clinic.max_users} users. '
                'Please upgrade your subscription to add more staff.',
                'warning',
            )
            return render_template('admin/staff_form.html', form=form, title='Add Staff Member', staff_user=None)

        email = form.email.data.strip().lower()
        username = form.username.data.strip()
        has_dup = False
        if User.query.filter(db.func.lower(User.email) == email).first():
            form.email.errors.append('A user with this email already exists.')
            has_dup = True
        if User.query.filter(db.func.lower(User.username) == username.lower()).first():
            form.username.errors.append('A user with this username already exists.')
            has_dup = True
        if has_dup:
            return render_template('admin/staff_form.html', form=form, title='Add Staff Member', staff_user=None)

        selected_role = db.session.get(Role, form.role_id.data)
        if not selected_role or selected_role.name in ('User', 'SuperAdmin'):
            flash('Invalid role selected.', 'danger')
            return render_template('admin/staff_form.html', form=form, title='Add Staff Member', staff_user=None)

        temp_password = _generate_temp_password()
        user = User(
            clinic_id=clinic_id,
            first_name=form.first_name.data.strip(),
            last_name=form.last_name.data.strip(),
            email=email,
            phone=form.phone.data.strip(),
            username=username,
            is_active=True,
            must_change_password=True,
        )
        user.set_password(temp_password)
        db.session.add(user)
        db.session.flush()

        db.session.add(UserRole(user_id=user.id, role_id=selected_role.id))

        photo_filename = None
        if form.photo.data:
            upload_dir = Path(current_app.root_path) / 'static' / 'uploads' / 'staff'
            photo_filename = validate_and_save_upload(form.photo.data, upload_dir)

        profile = StaffProfile(
            user_id=user.id,
            employee_id=_generate_employee_id(clinic_id),
            department=form.department.data.strip() if form.department.data else 'Front Desk',
            specialization=form.specialization.data.strip() if form.specialization.data else None,
            qualification=form.qualification.data.strip() if form.qualification.data else None,
            experience_years=form.experience_years.data,
            bio=form.bio.data.strip() if form.bio.data else None,
            cnic=form.cnic.data.strip() if form.cnic.data else None,
            joining_date=form.joining_date.data,
            photo_filename=photo_filename,
        )
        db.session.add(profile)
        log_activity(
            'CREATE',
            'User',
            user.id,
            f'Created staff user_id={user.id} ({user.username}) with role={selected_role.name} employee_id={profile.employee_id}',
        )
        db.session.commit()

        return render_template(
            'admin/staff_credentials.html',
            staff_user=user,
            role_name=selected_role.name,
            employee_id=profile.employee_id,
            temp_password=temp_password,
            action_label='created',
        )

    return render_template('admin/staff_form.html', form=form, title='Add Staff Member', staff_user=None)


@admin_bp.route('/staff/<int:id>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def edit_staff(id):
    clinic_id = get_current_tenant_id()
    staff_user = db.session.get(User, id)
    if not staff_user or staff_user.is_deleted or staff_user.clinic_id != clinic_id:
        abort(404)

    profile = staff_user.staff_profile
    roles = _staff_roles()
    form = StaffMemberForm(obj=staff_user)
    form.clinic_id.data = str(clinic_id or '')
    form.role_id.choices = [(r.id, r.name) for r in roles]

    if request.method == 'GET':
        if staff_user.user_roles.first():
            form.role_id.data = staff_user.user_roles.first().role_id
        if profile:
            form.department.data = profile.department
            form.specialization.data = profile.specialization
            form.qualification.data = profile.qualification
            form.experience_years.data = profile.experience_years
            form.bio.data = profile.bio
            form.cnic.data = profile.cnic
            form.joining_date.data = profile.joining_date

    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        username = form.username.data.strip()
        has_dup = False
        if User.query.filter(db.func.lower(User.email) == email, User.id != staff_user.id).first():
            form.email.errors.append('A user with this email already exists.')
            has_dup = True
        if User.query.filter(db.func.lower(User.username) == username.lower(), User.id != staff_user.id).first():
            form.username.errors.append('A user with this username already exists.')
            has_dup = True
        if has_dup:
            return render_template('admin/staff_form.html', form=form, title=f'Edit {staff_user.first_name} {staff_user.last_name}', staff_user=staff_user)

        new_role = db.session.get(Role, form.role_id.data)
        if not new_role or new_role.name in ('User', 'SuperAdmin'):
            flash('Invalid role selected.', 'danger')
            return render_template('admin/staff_form.html', form=form, title=f'Edit {staff_user.first_name} {staff_user.last_name}', staff_user=staff_user)

        old_roles = ', '.join(r.name for r in staff_user.roles) or 'None'

        if staff_user.id == current_user.id and new_role.name != 'Admin':
            flash('You cannot demote your own administrative account.', 'warning')
            return render_template('admin/staff_form.html', form=form, title=f'Edit {staff_user.first_name} {staff_user.last_name}', staff_user=staff_user)

        if staff_user.has_role('Admin') and new_role.name != 'Admin' and _count_active_admins(clinic_id, exclude_user_id=staff_user.id) == 0:
            flash('Cannot remove the Admin role from the last active administrator of this clinic.', 'warning')
            return render_template('admin/staff_form.html', form=form, title=f'Edit {staff_user.first_name} {staff_user.last_name}', staff_user=staff_user)

        staff_user.first_name = form.first_name.data.strip()
        staff_user.last_name = form.last_name.data.strip()
        staff_user.email = email
        staff_user.phone = form.phone.data.strip()
        staff_user.username = username

        existing_ur = staff_user.user_roles.first()
        if existing_ur:
            existing_ur.role_id = new_role.id
        else:
            db.session.add(UserRole(user_id=staff_user.id, role_id=new_role.id))

        if not profile:
            profile = StaffProfile(user_id=staff_user.id, employee_id=_generate_employee_id(clinic_id))
            db.session.add(profile)
        elif not profile.employee_id:
            profile.employee_id = _generate_employee_id(clinic_id)

        profile.department = form.department.data.strip() if form.department.data else 'Front Desk'
        profile.specialization = form.specialization.data.strip() if form.specialization.data else None
        profile.qualification = form.qualification.data.strip() if form.qualification.data else None
        profile.experience_years = form.experience_years.data
        profile.bio = form.bio.data.strip() if form.bio.data else None
        profile.cnic = form.cnic.data.strip() if form.cnic.data else None
        profile.joining_date = form.joining_date.data

        if form.photo.data:
            upload_dir = Path(current_app.root_path) / 'static' / 'uploads' / 'staff'
            profile.photo_filename = validate_and_save_upload(form.photo.data, upload_dir)

        log_activity(
            'UPDATE',
            'User',
            staff_user.id,
            f'Updated staff user_id={staff_user.id} old_role={old_roles} new_role={new_role.name}',
        )
        db.session.commit()

        flash(f'Staff member {staff_user.first_name} {staff_user.last_name} updated successfully.', 'success')
        return redirect(url_for('admin.staff'))

    return render_template('admin/staff_form.html', form=form, title=f'Edit {staff_user.first_name} {staff_user.last_name}', staff_user=staff_user)


def _set_staff_active_state(staff_user: User, active: bool):
    clinic_id = get_current_tenant_id()
    if not active:
        if staff_user.id == current_user.id:
            flash('You cannot deactivate your own administrative account.', 'warning')
            return False
        if staff_user.has_role('Admin') and _count_active_admins(clinic_id, exclude_user_id=staff_user.id) == 0:
            flash('Cannot deactivate the last active administrator of this clinic.', 'warning')
            return False

    staff_user.is_active = active
    roles_label = ', '.join(r.name for r in staff_user.roles) or 'None'
    action = 'ACTIVATE' if active else 'DEACTIVATE'
    log_activity(
        action,
        'User',
        staff_user.id,
        f'{action.title()}d staff user_id={staff_user.id} role={roles_label}',
    )
    db.session.commit()
    status_word = 'activated' if active else 'deactivated'
    flash(f'{staff_user.first_name} {staff_user.last_name} has been {status_word}. Historical records remain intact.', 'info')
    return True


@admin_bp.route('/staff/<int:id>/deactivate', methods=['POST'])
@login_required
@admin_required
def deactivate_staff(id):
    clinic_id = get_current_tenant_id()
    staff_user = db.session.get(User, id)
    if not staff_user or staff_user.is_deleted or staff_user.clinic_id != clinic_id:
        abort(404)
    _set_staff_active_state(staff_user, False)
    return redirect(url_for('admin.staff'))


@admin_bp.route('/staff/<int:id>/activate', methods=['POST'])
@login_required
@admin_required
def activate_staff(id):
    clinic_id = get_current_tenant_id()
    staff_user = db.session.get(User, id)
    if not staff_user or staff_user.is_deleted or staff_user.clinic_id != clinic_id:
        abort(404)
    _set_staff_active_state(staff_user, True)
    return redirect(url_for('admin.staff'))


@admin_bp.route('/staff/<int:id>/toggle', methods=['POST'])
@login_required
@admin_required
def toggle_staff(id):
    clinic_id = get_current_tenant_id()
    staff_user = db.session.get(User, id)
    if not staff_user or staff_user.is_deleted or staff_user.clinic_id != clinic_id:
        abort(404)
    _set_staff_active_state(staff_user, not staff_user.is_active)
    return redirect(url_for('admin.staff'))


@admin_bp.route('/staff/<int:id>/reset-password', methods=['POST'])
@login_required
@admin_required
def reset_staff_password(id):
    clinic_id = get_current_tenant_id()
    staff_user = db.session.get(User, id)
    if not staff_user or staff_user.is_deleted or staff_user.clinic_id != clinic_id:
        abort(404)

    temp_password = _generate_temp_password()
    staff_user.set_password(temp_password)
    staff_user.must_change_password = True
    roles_label = ', '.join(r.name for r in staff_user.roles) or 'None'
    log_activity(
        'RESET_PASSWORD',
        'User',
        staff_user.id,
        f'Admin reset temporary password for user_id={staff_user.id} role={roles_label}',
    )
    db.session.commit()

    return render_template(
        'admin/staff_credentials.html',
        staff_user=staff_user,
        role_name=roles_label,
        employee_id=staff_user.staff_profile.employee_id if staff_user.staff_profile else None,
        temp_password=temp_password,
        action_label='password reset',
    )


def _clinic_doctors_for_schedule(clinic_id: int):
    return (
        User.query
        .join(UserRole, User.id == UserRole.user_id)
        .join(Role, UserRole.role_id == Role.id)
        .filter(
            User.clinic_id == clinic_id,
            User.deleted_at.is_(None),
            User.is_active.is_(True),
            Role.name == 'Doctor',
        )
        .order_by(User.first_name, User.last_name)
        .all()
    )


def _has_schedule_overlap(clinic_id: int, doctor_id: int, day_of_week: int, start_time, end_time, exclude_id: int | None = None) -> bool:
    q = DoctorSchedule.query.filter(
        DoctorSchedule.clinic_id == clinic_id,
        DoctorSchedule.doctor_id == doctor_id,
        DoctorSchedule.day_of_week == day_of_week,
        DoctorSchedule.deleted_at.is_(None),
        DoctorSchedule.start_time < end_time,
        DoctorSchedule.end_time > start_time,
    )
    if exclude_id is not None:
        q = q.filter(DoctorSchedule.id != exclude_id)
    return q.first() is not None


@admin_bp.route('/schedules/new', methods=['GET', 'POST'])
@login_required
@admin_required
def create_schedule():
    clinic_id = get_current_tenant_id()
    doctors = _clinic_doctors_for_schedule(clinic_id)
    form = DoctorScheduleForm()
    form.doctor_id.choices = [(d.id, f'Dr. {d.first_name} {d.last_name}') for d in doctors]

    if form.validate_on_submit():
        if form.end_time.data <= form.start_time.data:
            form.end_time.errors.append('End time must be after start time.')
            return render_template('admin/schedule_form.html', form=form, title='Add Doctor Schedule', schedule=None)

        if form.max_appointments.data <= 0:
            form.max_appointments.errors.append('Max appointments must be greater than 0.')
            return render_template('admin/schedule_form.html', form=form, title='Add Doctor Schedule', schedule=None)

        doctor = db.session.get(User, form.doctor_id.data)
        if not doctor or doctor.is_deleted or not doctor.is_active or doctor.clinic_id != clinic_id or not doctor.has_role('Doctor'):
            flash('Selected user must be an active doctor in this clinic.', 'danger')
            return render_template('admin/schedule_form.html', form=form, title='Add Doctor Schedule', schedule=None)

        target_days = [form.day_of_week.data]
        for extra_day in (form.copy_to_days.data or []):
            if extra_day not in target_days:
                target_days.append(extra_day)

        for day in target_days:
            if _has_schedule_overlap(clinic_id, doctor.id, day, form.start_time.data, form.end_time.data):
                flash(
                    f'Overlapping shift detected for Dr. {doctor.first_name} {doctor.last_name} on {weekday_name(day)}.',
                    'danger',
                )
                return render_template('admin/schedule_form.html', form=form, title='Add Doctor Schedule', schedule=None)

        created_ids = []
        for day in target_days:
            sched = DoctorSchedule(
                clinic_id=clinic_id,
                doctor_id=doctor.id,
                day_of_week=day,
                start_time=form.start_time.data,
                end_time=form.end_time.data,
                max_appointments=form.max_appointments.data,
                is_available=form.is_available.data,
            )
            db.session.add(sched)
            db.session.flush()
            created_ids.append(sched.id)
            log_activity(
                'CREATE',
                'DoctorSchedule',
                sched.id,
                f'Added schedule for doctor_id={doctor.id} on {weekday_name(day)} ({form.start_time.data}-{form.end_time.data})',
            )

        db.session.commit()
        flash(f'Created {len(created_ids)} schedule shift(s) for Dr. {doctor.first_name} {doctor.last_name}.', 'success')
        return redirect(url_for('admin.staff'))

    return render_template('admin/schedule_form.html', form=form, title='Add Doctor Schedule', schedule=None)


@admin_bp.route('/schedules/<int:id>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def edit_schedule(id):
    clinic_id = get_current_tenant_id()
    sched = db.session.get(DoctorSchedule, id)
    if not sched or sched.is_deleted or sched.clinic_id != clinic_id:
        abort(404)

    doctors = _clinic_doctors_for_schedule(clinic_id)
    form = DoctorScheduleForm(obj=sched)
    form.doctor_id.choices = [(d.id, f'Dr. {d.first_name} {d.last_name}') for d in doctors]

    if form.validate_on_submit():
        if form.end_time.data <= form.start_time.data:
            form.end_time.errors.append('End time must be after start time.')
            return render_template('admin/schedule_form.html', form=form, title='Edit Doctor Schedule', schedule=sched)

        if form.max_appointments.data <= 0:
            form.max_appointments.errors.append('Max appointments must be greater than 0.')
            return render_template('admin/schedule_form.html', form=form, title='Edit Doctor Schedule', schedule=sched)

        doctor = db.session.get(User, form.doctor_id.data)
        if not doctor or doctor.is_deleted or not doctor.is_active or doctor.clinic_id != clinic_id or not doctor.has_role('Doctor'):
            flash('Selected user must be an active doctor in this clinic.', 'danger')
            return render_template('admin/schedule_form.html', form=form, title='Edit Doctor Schedule', schedule=sched)

        if _has_schedule_overlap(clinic_id, doctor.id, form.day_of_week.data, form.start_time.data, form.end_time.data, exclude_id=sched.id):
            flash(
                f'Overlapping shift detected for Dr. {doctor.first_name} {doctor.last_name} on {weekday_name(form.day_of_week.data)}.',
                'danger',
            )
            return render_template('admin/schedule_form.html', form=form, title='Edit Doctor Schedule', schedule=sched)

        sched.doctor_id = doctor.id
        sched.day_of_week = form.day_of_week.data
        sched.start_time = form.start_time.data
        sched.end_time = form.end_time.data
        sched.max_appointments = form.max_appointments.data
        sched.is_available = form.is_available.data

        log_activity(
            'UPDATE',
            'DoctorSchedule',
            sched.id,
            f'Updated schedule_id={sched.id} for doctor_id={doctor.id} on {weekday_name(sched.day_of_week)}',
        )
        db.session.commit()
        flash('Doctor schedule updated successfully.', 'success')
        return redirect(url_for('admin.staff'))

    return render_template('admin/schedule_form.html', form=form, title='Edit Doctor Schedule', schedule=sched)


@admin_bp.route('/schedules/<int:id>/delete', methods=['POST'])
@login_required
@admin_required
def delete_schedule(id):
    clinic_id = get_current_tenant_id()
    sched = db.session.get(DoctorSchedule, id)
    if not sched or sched.is_deleted or sched.clinic_id != clinic_id:
        abort(404)

    sched.soft_delete(current_user.id)
    log_activity('DELETE', 'DoctorSchedule', sched.id, f'Deleted schedule_id={sched.id} for doctor_id={sched.doctor_id}')
    db.session.commit()
    flash('Schedule shift removed.', 'info')
    return redirect(url_for('admin.staff'))


@admin_bp.route('/services')
@login_required
@admin_required
def services_list():
    clinic = get_current_clinic()
    clinic_id = clinic.id if clinic else None
    search_q = request.args.get('q', '').strip()
    category_filter = request.args.get('category', '')

    query = ClinicService.query_active()
    if clinic_id:
        query = query.filter_by(clinic_id=clinic_id)
    if search_q:
        query = query.filter(
            (ClinicService.name.ilike(f'%{search_q}%')) |
            (ClinicService.code.ilike(f'%{search_q}%'))
        )
    if category_filter:
        query = query.filter_by(category=category_filter)

    services = query.order_by(ClinicService.category, ClinicService.name).all()
    categories = ['Consultation', 'Vaccination', 'Surgery', 'Grooming', 'Boarding', 'Laboratory', 'Dental', 'Emergency', 'Other']
    currency = clinic.currency if clinic and getattr(clinic, 'currency', None) else 'PKR'
    return render_template(
        'admin/services.html',
        services=services,
        categories=categories,
        search_q=search_q,
        selected_category=category_filter,
        currency=currency
    )


@admin_bp.route('/services/new', methods=['GET', 'POST'])
@login_required
@admin_required
def create_service():
    form = ClinicServiceForm()
    if form.validate_on_submit():
        clinic = get_current_clinic()
        clinic_id = clinic.id if clinic else 1

        service = ClinicService(
            clinic_id=clinic_id,
            name=form.name.data.strip(),
            code=form.code.data.strip() if form.code.data else None,
            category=form.category.data,
            price=form.price.data or Decimal('0.00'),
            duration_minutes=form.duration_minutes.data or 30,
            description=form.description.data.strip() if form.description.data else None,
            is_active=form.is_active.data
        )
        db.session.add(service)
        log_activity('CREATE', 'ClinicService', None, f'Added service {service.name} (PKR {service.price})')
        db.session.commit()

        flash(f'Service "{service.name}" added to price list.', 'success')
        return redirect(url_for('admin.services_list'))

    return render_template('admin/service_form.html', form=form, title='Add Service to Price List', service=None)


@admin_bp.route('/services/<int:id>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def edit_service(id):
    service = ClinicService.query_active().filter_by(id=id).first_or_404()
    form = ClinicServiceForm(obj=service)

    if form.validate_on_submit():
        service.name = form.name.data.strip()
        service.code = form.code.data.strip() if form.code.data else None
        service.category = form.category.data
        service.price = form.price.data or Decimal('0.00')
        service.duration_minutes = form.duration_minutes.data or 30
        service.description = form.description.data.strip() if form.description.data else None
        service.is_active = form.is_active.data

        log_activity('UPDATE', 'ClinicService', service.id, f'Updated service {service.name}')
        db.session.commit()

        flash(f'Service "{service.name}" updated successfully.', 'success')
        return redirect(url_for('admin.services_list'))

    return render_template('admin/service_form.html', form=form, title=f'Edit Service: {service.name}', service=service)


@admin_bp.route('/services/<int:id>/toggle', methods=['POST'])
@login_required
@admin_required
def toggle_service(id):
    service = ClinicService.query_active().filter_by(id=id).first_or_404()
    service.is_active = not service.is_active
    db.session.commit()
    status = 'activated' if service.is_active else 'deactivated'
    flash(f'Service "{service.name}" {status}.', 'info')
    return redirect(url_for('admin.services_list'))


@admin_bp.route('/clinics')
@login_required
@admin_required
def clinics():
    clinic_list = Clinic.query_active().all()
    departments = Department.query_active().all()
    rooms = Room.query_active().all()
    return render_template('admin/clinics.html', clinics=clinic_list, departments=departments, rooms=rooms)


@admin_bp.route('/settings', methods=['GET', 'POST'])
@login_required
@admin_required
def settings():
    clinic = get_current_clinic()
    if not clinic:
        clinic = Clinic.query.first()
    if not clinic:
        flash('No clinic record found. Please complete initial setup.', 'warning')
        return redirect(url_for('auth.setup'))

    form = ClinicSettingsForm(obj=clinic)
    if form.validate_on_submit():
        clinic.name = form.name.data.strip()
        clinic.license_number = form.license_number.data.strip() if form.license_number.data else None
        clinic.phone = form.phone.data.strip()
        clinic.email = form.email.data.strip()
        clinic.address = form.address.data.strip()
        clinic.city = form.city.data.strip()
        clinic.currency = (form.currency.data.strip() or 'PKR').upper()
        clinic.tax_rate = Decimal(str(form.tax_rate.data or 0.0))
        clinic.invoice_prefix = (form.invoice_prefix.data.strip() or 'INV-').upper()
        clinic.appointment_slot_length = form.appointment_slot_length.data or 30
        clinic.working_hours_start = form.working_hours_start.data
        clinic.working_hours_end = form.working_hours_end.data
        clinic.receipt_footer = form.receipt_footer.data.strip() if form.receipt_footer.data else None

        if form.logo.data:
            upload_dir = Path(current_app.root_path) / 'static' / 'uploads' / 'clinic'
            saved_name = validate_and_save_upload(form.logo.data, upload_dir)
            clinic.logo_filename = saved_name

        log_activity('UPDATE', 'Clinic', clinic.id, f'Admin {current_user.username} updated clinic configuration.')
        db.session.commit()
        flash('Clinic settings saved successfully.', 'success')
        return redirect(url_for('admin.settings'))

    payment_methods = PaymentMethod.query.filter(
        (PaymentMethod.clinic_id == clinic.id) | (PaymentMethod.clinic_id.is_(None))
    ).order_by(PaymentMethod.name).all()
    pm_form = PaymentMethodForm()
    return render_template(
        'admin/settings.html',
        clinic=clinic,
        form=form,
        payment_methods=payment_methods,
        pm_form=pm_form
    )


@admin_bp.route('/settings/payment-methods/new', methods=['POST'])
@login_required
@admin_required
def add_payment_method():
    clinic = get_current_clinic()
    clinic_id = clinic.id if clinic else None
    form = PaymentMethodForm()
    if form.validate_on_submit():
        pm = PaymentMethod(
            clinic_id=clinic_id,
            name=form.name.data.strip(),
            description=form.description.data.strip() if form.description.data else None,
            is_active=form.is_active.data
        )
        db.session.add(pm)
        log_activity('CREATE', 'PaymentMethod', None, f'Added payment method {pm.name}')
        db.session.commit()
        flash(f'Payment method "{pm.name}" added successfully.', 'success')
    else:
        flash('Failed to add payment method. Please check inputs.', 'danger')
    return redirect(url_for('admin.settings'))


@admin_bp.route('/settings/payment-methods/<int:id>/toggle', methods=['POST'])
@login_required
@admin_required
def toggle_payment_method(id):
    pm = db.session.get(PaymentMethod, id)
    if not pm:
        flash('Payment method not found.', 'danger')
        return redirect(url_for('admin.settings'))
    pm.is_active = not pm.is_active
    db.session.commit()
    status = 'activated' if pm.is_active else 'deactivated'
    flash(f'Payment method "{pm.name}" {status}.', 'info')
    return redirect(url_for('admin.settings'))


