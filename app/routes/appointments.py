import csv
import io
try:
    from datetime import UTC, date, datetime, time, timedelta
except ImportError:
    from datetime import date, datetime, time, timedelta, timezone
    UTC = timezone.utc

from flask import (
    Blueprint,
    Response,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.forms.appointments import AppointmentForm, StatusUpdateForm
from app.forms.fields import hydrate_lookup_choice, resolve_tenant_record
from app.services.charges import cancel_pending_charge, create_charge_from_appointment
from app.services.recommendations import cancel_appointment_record, get_unavailability_alternatives
from app.models import (
    Appointment,
    AppointmentRescheduleRequest,
    AppointmentStatusHistory,
    AppointmentType,
    Clinic,
    DoctorSchedule,
    PatientNotification,
    Pet,
    QueueToken,
    Room,
    User,
    log_activity,
)
from app.utils.appointments import (
    check_appointment_conflict,
    check_doctor_schedule_status,
    compute_appointment_window,
    get_doctor_day_slots,
    get_next_free_slots,
)
from app.utils.decorators import staff_required
from app.utils.staff import get_doctor_choices, weekday_name
from app.utils.tenant import (
    assert_pet_owner_access,
    assert_tenant_access,
    get_current_tenant_id,
    is_doctor_only,
    is_pet_owner_only,
    scope_pet_related_query,
    tenant_filter,
)

appointments_bp = Blueprint('appointments', __name__, url_prefix='/appointments')


@appointments_bp.route('/')
@login_required
def index():
    filter_mode = request.args.get('filter', 'today')  # today, upcoming, past, all
    status_filter = request.args.get('status', '')
    view_mode = request.args.get('view', 'list')  # list, calendar
    page = request.args.get('page', 1, type=int)

    today = date.today()
    query = tenant_filter(Appointment.query_active(), Appointment)
    query = scope_pet_related_query(query, Appointment.pet_id)
    if is_doctor_only():
        query = query.filter(Appointment.doctor_id == current_user.id)

    if filter_mode == 'today':
        query = query.filter(Appointment.appointment_date == today)
    elif filter_mode == 'upcoming':
        query = query.filter(Appointment.appointment_date >= today)
    elif filter_mode == 'past':
        query = query.filter(Appointment.appointment_date < today)

    if status_filter:
        query = query.filter(Appointment.status == status_filter)

    pagination = query.order_by(Appointment.appointment_date.asc(), Appointment.appointment_time.asc()).paginate(
        page=page, per_page=15, error_out=False
    )

    calendar_appointments = []
    if view_mode == 'calendar':
        # Retrieve all appointments for current month view within the user's authorized scope
        cal_query = tenant_filter(Appointment.query_active(), Appointment)
        cal_query = scope_pet_related_query(cal_query, Appointment.pet_id)
        if is_doctor_only():
            cal_query = cal_query.filter(Appointment.doctor_id == current_user.id)
        calendar_appointments = cal_query.order_by(Appointment.appointment_date.asc(), Appointment.appointment_time.asc()).limit(100).all()

    return render_template(
        'appointments/index.html',
        pagination=pagination,
        filter_mode=filter_mode,
        status_filter=status_filter,
        view_mode=view_mode,
        calendar_appointments=calendar_appointments,
        today=today
    )


def _book_appointment_from_form(
    form: AppointmentForm,
    clinic_id: int,
    title: str,
    initial_status: str = 'Scheduled',
    enforce_past_check: bool = True,
    audit_prefix: str = 'Booked appointment',
):
    """Shared transactional booking flow for create() and walk_in()."""
    pet = resolve_tenant_record(Pet, form.pet_id.data)
    if not pet:
        flash('Selected pet was not found or access denied.', 'danger')
        return render_template('appointments/form.html', form=form, title=title), 403
    assert_pet_owner_access(pet)

    target_clinic_id = clinic_id or form.clinic_id.data
    apt_type = db.session.get(AppointmentType, form.appointment_type_id.data)
    duration = (apt_type.duration_minutes if apt_type and apt_type.duration_minutes else 30)
    room_id = form.room_id.data if form.room_id.data and int(form.room_id.data) > 0 else None

    if enforce_past_check:
        requested_dt = datetime.combine(form.appointment_date.data, form.appointment_time.data)
        if requested_dt < datetime.now() - timedelta(minutes=5):
            msg = 'Appointment date and time cannot be in the past.'
            form.appointment_time.errors.append(msg)
            flash(msg, 'danger')
            return render_template('appointments/form.html', form=form, title=title)

    is_override = bool(form.is_override.data)
    override_reason = (form.override_reason.data or '').strip()
    if is_override:
        if not _can_override_conflict():
            msg = 'Only Admin or Doctor roles can perform an emergency double-book override.'
            form.is_override.errors.append(msg)
            flash(msg, 'danger')
            return render_template('appointments/form.html', form=form, title=title), 403
        if not override_reason:
            msg = 'Please enter an emergency override reason when double-booking.'
            form.override_reason.errors.append(msg)
            flash(msg, 'danger')
            return render_template('appointments/form.html', form=form, title=title)

    doctor_obj = db.session.get(User, form.doctor_id.data)
    sched_warn, is_strict = check_doctor_schedule_status(
        target_clinic_id,
        doctor_obj,
        form.appointment_date.data,
        form.appointment_time.data,
    )
    if sched_warn and is_strict:
        form.appointment_time.errors.append(sched_warn)
        flash(sched_warn, 'danger')
        return render_template('appointments/form.html', form=form, title=title)
    if sched_warn:
        flash(sched_warn, 'warning')

    if db.engine.dialect.name == 'postgresql' and form.doctor_id.data:
        db.session.query(User.id).filter(User.id == form.doctor_id.data).with_for_update().first()

    conflict = check_appointment_conflict(
        doctor_id=form.doctor_id.data,
        appointment_date=form.appointment_date.data,
        appointment_time=form.appointment_time.data,
        duration_minutes=duration,
        room_id=room_id,
        pet_id=pet.id,
        clinic_id=target_clinic_id,
        allow_doctor_override=is_override,
    )
    if conflict:
        return _render_conflict_form(form, conflict, target_clinic_id, duration, title)

    start_at, end_at = compute_appointment_window(form.appointment_date.data, form.appointment_time.data, duration)
    token_num = None
    appointment = None
    for attempt in range(3):
        try:
            appointment = Appointment(
                pet_id=pet.id,
                doctor_id=form.doctor_id.data,
                clinic_id=target_clinic_id,
                room_id=room_id,
                appointment_type_id=form.appointment_type_id.data,
                appointment_date=form.appointment_date.data,
                appointment_time=form.appointment_time.data,
                duration_minutes=duration,
                start_at=start_at,
                end_at=end_at,
                is_override=is_override,
                override_reason=override_reason if is_override else None,
                reason=form.reason.data,
                notes=form.notes.data,
                status=initial_status,
                created_by=current_user.id,
            )
            db.session.add(appointment)
            db.session.flush()

            token_num = _next_queue_token_number(target_clinic_id, appointment.appointment_date, offset=attempt)
            token = QueueToken(
                clinic_id=target_clinic_id,
                appointment_id=appointment.id,
                token_date=appointment.appointment_date,
                token_number=token_num,
                status='Waiting',
            )
            db.session.add(token)

            history_note = f'Initial appointment {initial_status.lower()}'
            if is_override:
                history_note = f'Emergency double-book override: {override_reason}'
            db.session.add(
                AppointmentStatusHistory(
                    appointment_id=appointment.id,
                    old_status=None,
                    new_status=initial_status,
                    changed_by=current_user.id,
                    notes=history_note,
                )
            )

            audit_msg = f'{audit_prefix} for pet ID {appointment.pet_id} with Dr. ID {appointment.doctor_id} (token {token_num})'
            if is_override:
                audit_msg += f' [OVERRIDE: {override_reason}]'
            log_activity('CREATE', 'Appointment', appointment.id, audit_msg)
            db.session.commit()
            break
        except IntegrityError as exc:
            db.session.rollback()
            err_str = str(exc).lower()
            if 'uq_appointments_doctor_no_overlap' in err_str:
                return _render_conflict_form(
                    form,
                    'Doctor schedule conflict: This slot was just booked by another user.',
                    target_clinic_id,
                    duration,
                    title,
                )
            if 'uq_queue_token_clinic_date_num' in err_str and attempt < 2:
                continue
            if attempt == 2:
                return _render_conflict_form(
                    form,
                    'Unable to complete booking due to a concurrent update. Please try again.',
                    target_clinic_id,
                    duration,
                    title,
                )

    flash(f'Appointment booked successfully! Queue Token #{token_num} issued.', 'success')
    return redirect(url_for('appointments.view', id=appointment.id))


@appointments_bp.route('/walk-in', methods=['GET', 'POST'])
@login_required
@staff_required
def walk_in():
    clinic_id = get_current_tenant_id()
    if AppointmentType.query_active().count() == 0:
        db.session.add_all([
            AppointmentType(name='Routine Consultation', duration_minutes=30, base_fee=1500.00),
            AppointmentType(name='Walk-in Emergency Intake', duration_minutes=30, base_fee=2000.00),
        ])
        db.session.commit()

    form = AppointmentForm()
    hydrate_lookup_choice(form.pet_id, Pet, lambda p: f"{p.name} ({p.species.name})")
    _populate_appointment_form_choices(form, clinic_id)

    if request.method == 'GET':
        now = datetime.now()
        form.appointment_date.data = date.today()
        form.appointment_time.data = time(now.hour, now.minute)
        form.reason.data = 'Walk-in consultation'

    if form.validate_on_submit():
        return _book_appointment_from_form(
            form,
            clinic_id=clinic_id,
            title='Walk-in Patient Quick Intake',
            initial_status='Checked-In',
            enforce_past_check=False,
            audit_prefix='Walk-in intake',
        )

    return render_template('appointments/form.html', form=form, title='Walk-in Patient Quick Intake')



def _populate_appointment_form_choices(form: AppointmentForm, clinic_id: int):
    form.doctor_id.choices = get_doctor_choices(clinic_id)
    form.clinic_id.choices = [(c.id, c.name) for c in Clinic.query_active().all()]
    rooms = tenant_filter(Room.query_active(), Room).order_by(Room.room_number).all() if clinic_id else []
    form.room_id.choices = [(0, '-- Any Room --')] + [(r.id, f'{r.room_number} ({r.room_type or "Room"})') for r in rooms]
    form.appointment_type_id.choices = [(t.id, f"{t.name} (PKR {t.base_fee:.2f})") for t in AppointmentType.query_active().all()]


def _can_override_conflict() -> bool:
    return current_user.has_role('Admin') or current_user.has_role('Doctor')


def _next_queue_token_number(clinic_id: int, token_date: date, offset: int = 0) -> str:
    existing = (
        QueueToken.query
        .filter(QueueToken.clinic_id == clinic_id, QueueToken.token_date == token_date)
        .all()
    )
    max_seq = 0
    for qt in existing:
        if qt.token_number and '-' in qt.token_number:
            try:
                max_seq = max(max_seq, int(qt.token_number.split('-', 1)[1]))
            except ValueError:
                pass
    return f'Q-{(max_seq + 1 + offset):03d}'


def _render_conflict_form(form: AppointmentForm, conflict_msg: str, clinic_id: int, duration: int, title: str, appointment=None):
    form.appointment_time.errors.append(conflict_msg)
    flash(conflict_msg, 'danger')
    free_slots = get_next_free_slots(
        clinic_id,
        form.doctor_id.data,
        form.appointment_date.data,
        after_time=form.appointment_time.data,
        duration_minutes=duration,
        limit=3,
        exclude_appointment_id=appointment.id if appointment else None,
    )
    return render_template(
        'appointments/form.html',
        form=form,
        title=title,
        appointment=appointment,
        free_slots=free_slots,
    ), 200


def _validated_bookable_clinic(clinic_id):
    """Return the Clinic if it exists, is active and not deleted."""
    if not clinic_id:
        return None
    clinic = db.session.get(Clinic, clinic_id)
    if clinic and clinic.is_active and clinic.deleted_at is None:
        return clinic
    return None


@appointments_bp.route('/new', methods=['GET', 'POST'])
@login_required
def create():
    # Clinic chosen on the public map / clinic profile (?clinic_id=),
    # validated server-side; unknown/inactive ids are ignored safely.
    # Login redirect preserves the full URL via ?next=, so the chosen
    # clinic/doctor survive sign-in.
    tenant_clinic_id = get_current_tenant_id()
    form = AppointmentForm()
    if request.method == 'POST':
        chosen = _validated_bookable_clinic(form.clinic_id.data)
    else:
        chosen = _validated_bookable_clinic(request.args.get('clinic_id', type=int))
    clinic_id = chosen.id if chosen else tenant_clinic_id
    _populate_appointment_form_choices(form, clinic_id)
    if request.method == 'GET' and clinic_id:
        form.clinic_id.data = clinic_id

    # Pre-select doctor if passed in query param (e.g. from a doctor
    # profile window's Book button); only if they are a bookable choice
    # at the chosen clinic.
    pre_doctor = request.args.get('doctor_id', type=int)
    if pre_doctor and request.method == 'GET':
        if pre_doctor in [choice_id for choice_id, _ in form.doctor_id.choices]:
            form.doctor_id.data = pre_doctor

    # Pre-select pet if passed in query param
    pre_pet = request.args.get('pet_id', type=int)
    if pre_pet and request.method == 'GET':
        if is_pet_owner_only():
            owner = getattr(current_user, 'owner_profile', None)
            pre_pet_obj = Pet.query_active().filter_by(id=pre_pet).first()
            if owner and pre_pet_obj and pre_pet_obj.owner_id == owner.id:
                form.pet_id.data = pre_pet
        else:
            form.pet_id.data = pre_pet

    if is_pet_owner_only():
        owner = getattr(current_user, 'owner_profile', None)
        owner_pets = [p for p in owner.pets if not p.is_deleted] if owner else []
        form.pet_id.choices = [(0, 'Select your pet...')] + [
            (p.id, f"{p.name} ({p.species.name})") for p in owner_pets
        ]
    else:
        hydrate_lookup_choice(form.pet_id, Pet, lambda p: f"{p.name} ({p.species.name})")

    if form.validate_on_submit():
        # Doctor must belong to the chosen clinic.
        if form.doctor_id.data not in [cid for cid, _ in form.doctor_id.choices]:
            form.doctor_id.errors.append('Please choose a doctor at the selected clinic.')
            flash('Please choose a doctor at the selected clinic.', 'danger')
        else:
            return _book_appointment_from_form(
                form,
                clinic_id=clinic_id,
                title='Book New Appointment',
                initial_status='Scheduled',
                enforce_past_check=True,
                audit_prefix='Booked appointment',
            )

    selected_clinic = _validated_bookable_clinic(clinic_id)
    return render_template(
        'appointments/form.html', form=form, title='Book New Appointment',
        selected_clinic=selected_clinic,
    )


@appointments_bp.route('/<int:id>')
@login_required
def view(id):
    appointment = Appointment.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(appointment)
    assert_pet_owner_access(appointment)
    if is_doctor_only() and appointment.doctor_id != current_user.id:
        abort(403)
    status_form = StatusUpdateForm()
    status_form.new_status.data = appointment.status
    clinic = db.session.get(Clinic, appointment.clinic_id)
    return render_template('appointments/view.html', appointment=appointment, status_form=status_form, clinic=clinic)


@appointments_bp.route('/<int:id>/edit', methods=['GET', 'POST'])
@login_required
@staff_required
def edit(id):
    appointment = Appointment.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(appointment)
    clinic_id = get_current_tenant_id() or appointment.clinic_id
    form = AppointmentForm(obj=appointment)

    hydrate_lookup_choice(form.pet_id, Pet, lambda p: f"{p.name} ({p.species.name})", appointment.pet_id)
    _populate_appointment_form_choices(form, clinic_id)

    if form.validate_on_submit():
        pet = resolve_tenant_record(Pet, form.pet_id.data)
        if not pet:
            flash('Selected pet was not found or access denied.', 'danger')
            return render_template('appointments/form.html', form=form, title=f'Reschedule Appointment #{appointment.id}', appointment=appointment), 403

        apt_type = db.session.get(AppointmentType, form.appointment_type_id.data)
        duration = (apt_type.duration_minutes if apt_type and apt_type.duration_minutes else 30)
        room_id = form.room_id.data if form.room_id.data and int(form.room_id.data) > 0 else None

        datetime_changed = (
            form.appointment_date.data != appointment.appointment_date
            or form.appointment_time.data != appointment.appointment_time
        )
        if datetime_changed:
            requested_dt = datetime.combine(form.appointment_date.data, form.appointment_time.data)
            if requested_dt < datetime.now() - timedelta(minutes=5):
                msg = 'Appointment date and time cannot be in the past.'
                form.appointment_time.errors.append(msg)
                flash(msg, 'danger')
                return render_template('appointments/form.html', form=form, title=f'Reschedule Appointment #{appointment.id}', appointment=appointment)

        is_override = bool(form.is_override.data)
        override_reason = (form.override_reason.data or '').strip()
        if is_override:
            if not _can_override_conflict():
                msg = 'Only Admin or Doctor roles can perform an emergency double-book override.'
                form.is_override.errors.append(msg)
                flash(msg, 'danger')
                return render_template('appointments/form.html', form=form, title=f'Reschedule Appointment #{appointment.id}', appointment=appointment), 403
            if not override_reason:
                msg = 'Please enter an emergency override reason when double-booking.'
                form.override_reason.errors.append(msg)
                flash(msg, 'danger')
                return render_template('appointments/form.html', form=form, title=f'Reschedule Appointment #{appointment.id}', appointment=appointment)

        if db.engine.dialect.name == 'postgresql' and form.doctor_id.data:
            db.session.query(User.id).filter(User.id == form.doctor_id.data).with_for_update().first()

        conflict = check_appointment_conflict(
            doctor_id=form.doctor_id.data,
            appointment_date=form.appointment_date.data,
            appointment_time=form.appointment_time.data,
            duration_minutes=duration,
            room_id=room_id,
            pet_id=pet.id,
            clinic_id=clinic_id,
            exclude_appointment_id=appointment.id,
            allow_doctor_override=is_override,
        )
        if conflict:
            return _render_conflict_form(form, conflict, clinic_id, duration, f'Reschedule Appointment #{appointment.id}', appointment=appointment)

        start_at, end_at = compute_appointment_window(form.appointment_date.data, form.appointment_time.data, duration)
        appointment.pet_id = pet.id
        appointment.doctor_id = form.doctor_id.data
        appointment.room_id = room_id
        appointment.appointment_type_id = form.appointment_type_id.data
        appointment.appointment_date = form.appointment_date.data
        appointment.appointment_time = form.appointment_time.data
        appointment.duration_minutes = duration
        appointment.start_at = start_at
        appointment.end_at = end_at
        appointment.is_override = is_override
        appointment.override_reason = override_reason if is_override else None
        appointment.needs_reassignment = False
        appointment.reason = form.reason.data
        appointment.notes = form.notes.data

        audit_msg = f'Rescheduled appointment #{appointment.id}'
        if is_override:
            audit_msg += f' [OVERRIDE: {override_reason}]'
        log_activity('UPDATE', 'Appointment', appointment.id, audit_msg)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return _render_conflict_form(
                form,
                'Doctor schedule conflict: This slot was just booked by another user.',
                clinic_id,
                duration,
                f'Reschedule Appointment #{appointment.id}',
                appointment=appointment,
            )

        flash(f'Appointment #{appointment.id} updated successfully.', 'success')
        return redirect(url_for('appointments.view', id=appointment.id))

    return render_template('appointments/form.html', form=form, title=f'Reschedule Appointment #{appointment.id}', appointment=appointment)


@appointments_bp.route('/<int:id>/cancel', methods=['POST'])
@login_required
def cancel(id):
    appointment = Appointment.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(appointment)
    assert_pet_owner_access(appointment)
    if is_doctor_only() and appointment.doctor_id != current_user.id:
        abort(403)

    reason_input = request.form.get('reason') or request.form.get('notes')
    bypass = not is_pet_owner_only()
    ok, msg, billing_warn = cancel_appointment_record(
        appointment,
        current_user,
        reason=reason_input,
        bypass_policy=bypass,
    )
    if not ok:
        db.session.rollback()
        flash(msg, 'danger')
        return redirect(url_for('appointments.view', id=appointment.id))

    db.session.commit()
    flash(msg, 'success')
    if billing_warn and bypass:
        flash(billing_warn, 'warning')
    return redirect(url_for('appointments.view', id=appointment.id))


@appointments_bp.route('/<int:id>/status', methods=['POST'])
@login_required
@staff_required
def update_status(id):
    appointment = Appointment.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(appointment)
    form = StatusUpdateForm()
    if form.validate_on_submit():
        old_stat = appointment.status
        new_stat = form.new_status.data

        if old_stat != new_stat:
            if old_stat in ('Cancelled', 'No-Show') and new_stat not in ('Cancelled', 'No-Show'):
                dur = (
                    getattr(appointment, 'duration_minutes', None)
                    or (appointment.appointment_type.duration_minutes if appointment.appointment_type else None)
                    or 30
                )
                conflict = check_appointment_conflict(
                    doctor_id=appointment.doctor_id,
                    appointment_date=appointment.appointment_date,
                    appointment_time=appointment.appointment_time,
                    duration_minutes=dur,
                    room_id=appointment.room_id,
                    pet_id=appointment.pet_id,
                    clinic_id=appointment.clinic_id,
                    exclude_appointment_id=appointment.id,
                    allow_doctor_override=bool(appointment.is_override),
                )
                if conflict:
                    flash(f'Cannot reactivate appointment: {conflict}', 'danger')
                    return redirect(url_for('appointments.view', id=appointment.id))

            appointment.status = new_stat
            
            # Sync Queue Token status if exists
            if appointment.queue_token:
                if new_stat == 'In-Consultation':
                    appointment.queue_token.status = 'Serving'
                    appointment.queue_token.called_at = datetime.now(UTC)
                elif new_stat == 'Completed':
                    appointment.queue_token.status = 'Completed'
                    appointment.queue_token.completed_at = datetime.now(UTC)
                elif new_stat in ['Cancelled', 'No-Show']:
                    appointment.queue_token.status = 'Cancelled'

            # Record Status History
            history = AppointmentStatusHistory(
                appointment_id=appointment.id,
                old_status=old_stat,
                new_status=new_stat,
                changed_by=current_user.id,
                notes=form.notes.data
            )
            db.session.add(history)
            if new_stat == 'Completed':
                create_charge_from_appointment(appointment, created_by=current_user.id)
            elif new_stat in ('Cancelled', 'No-Show'):
                cancel_pending_charge('Appointment', appointment.id, clinic_id=appointment.clinic_id)
            log_activity('UPDATE', 'Appointment', appointment.id, f'Changed status from {old_stat} to {new_stat}')
            db.session.commit()
            flash(f'Appointment status changed to {new_stat}.', 'success')

    return redirect(url_for('appointments.view', id=appointment.id))


@appointments_bp.route('/export/csv')
@login_required
@staff_required
def export_csv():
    query = tenant_filter(Appointment.query_active(), Appointment)
    if is_doctor_only():
        query = query.filter(Appointment.doctor_id == current_user.id)
    appointments = query.order_by(Appointment.appointment_date.desc(), Appointment.appointment_time.desc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        'Appointment ID',
        'Date',
        'Time',
        'Doctor Name',
        'Pet Name',
        'Owner Name',
        'Visit Type',
        'Status',
        'Reason',
    ])

    for apt in appointments:
        doc_name = f"Dr. {apt.doctor.first_name} {apt.doctor.last_name}" if apt.doctor else 'Unassigned'
        pet_name = apt.pet.name if apt.pet else 'N/A'
        owner_name = apt.pet.owner.full_name if apt.pet and apt.pet.owner else 'N/A'
        type_name = apt.appointment_type.name if apt.appointment_type else 'General Visit'

        writer.writerow([
            apt.id,
            apt.appointment_date.strftime('%Y-%m-%d') if apt.appointment_date else '',
            apt.appointment_time.strftime('%H:%M') if apt.appointment_time else '',
            doc_name,
            pet_name,
            owner_name,
            type_name,
            apt.status,
            apt.reason or '',
        ])

    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename=appointments_report.csv'},
    )


@appointments_bp.route('/<int:id>/delete', methods=['POST'])
@login_required
@staff_required
def delete(id):
    appointment = Appointment.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(appointment)
    appointment.soft_delete(user_id=current_user.id)
    log_activity('DELETE', 'Appointment', appointment.id, f'Soft-deleted appointment #{appointment.id}')
    db.session.commit()

    flash(f'Appointment #{appointment.id} moved to Recycle Bin.', 'warning')
    return redirect(url_for('appointments.index'))


@appointments_bp.route('/api/schedule-check')
@login_required
def schedule_check():
    """Non-blocking schedule hint for the appointment booking form."""
    clinic_id = get_current_tenant_id()
    doctor_id = request.args.get('doctor_id', type=int)
    date_str = (request.args.get('date') or '').strip()
    time_str = (request.args.get('time') or '').strip()

    if not doctor_id or not date_str:
        return jsonify({'warning': None})

    try:
        target_date = date.fromisoformat(date_str)
    except ValueError:
        return jsonify({'warning': None})

    target_time = None
    if time_str:
        for fmt in ('%H:%M', '%H:%M:%S'):
            try:
                target_time = datetime.strptime(time_str, fmt).time()
                break
            except ValueError:
                continue

    doctor = User.query.filter_by(id=doctor_id, clinic_id=clinic_id).first()
    if not doctor or doctor.is_deleted:
        return jsonify({'warning': None})

    warn_msg, _ = check_doctor_schedule_status(clinic_id, doctor, target_date, target_time)
    return jsonify({'warning': warn_msg})


@appointments_bp.route('/slots')
@login_required
def slots():
    """Return free and booked slots for a doctor, date, and appointment type."""
    clinic_id = get_current_tenant_id()
    doctor_id = request.args.get('doctor_id', type=int)
    date_str = (request.args.get('date') or '').strip()
    type_id = request.args.get('type_id', type=int)
    exclude_id = request.args.get('exclude_id', type=int)

    if not doctor_id or not date_str:
        return jsonify({'slots': [], 'duration_minutes': 30})

    try:
        target_date = date.fromisoformat(date_str)
    except ValueError:
        return jsonify({'slots': [], 'duration_minutes': 30})

    doctor = User.query.filter_by(id=doctor_id, clinic_id=clinic_id).first()
    if not doctor or doctor.is_deleted or not doctor.is_active:
        return jsonify({'slots': [], 'duration_minutes': 30})

    apt_type = db.session.get(AppointmentType, type_id) if type_id else None
    duration = apt_type.duration_minutes if apt_type and apt_type.duration_minutes else 30

    day_slots = get_doctor_day_slots(
        clinic_id,
        doctor_id,
        target_date,
        duration_minutes=duration,
        exclude_appointment_id=exclude_id,
    )
    return jsonify({'slots': day_slots, 'duration_minutes': duration, 'date': target_date.isoformat()})



@appointments_bp.route('/api/recommendations')
@login_required
def api_recommendations():
    """Return alternative doctors, next available dates, and same-day slots when a doctor is unavailable."""
    clinic_id = get_current_tenant_id()
    doctor_id = request.args.get('doctor_id', type=int)
    date_str = (request.args.get('date') or '').strip()
    type_id = request.args.get('type_id', type=int)
    time_str = (request.args.get('time') or '').strip()
    exclude_id = request.args.get('exclude_id', type=int)

    if not doctor_id or not date_str:
        return jsonify({'unavailable_reason': None, 'same_day_slots': [], 'alternative_doctors': [], 'next_available_dates': []})

    try:
        target_date = date.fromisoformat(date_str)
    except ValueError:
        return jsonify({'unavailable_reason': None, 'same_day_slots': [], 'alternative_doctors': [], 'next_available_dates': []})

    target_time = None
    if time_str:
        for fmt in ('%H:%M', '%H:%M:%S'):
            try:
                target_time = datetime.strptime(time_str, fmt).time()
                break
            except ValueError:
                continue

    data = get_unavailability_alternatives(
        clinic_id=clinic_id,
        doctor_id=doctor_id,
        target_date=target_date,
        appointment_type_id=type_id,
        target_time=target_time,
        exclude_appointment_id=exclude_id,
    )
    return jsonify(data)


@appointments_bp.route('/<int:id>/reschedule-choice', methods=['GET', 'POST'])
@login_required
def reschedule_choice(id):
    """Allow Pet Owner or Staff to reschedule an affected appointment using recommended alternatives."""
    appointment = Appointment.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(appointment)
    assert_pet_owner_access(appointment)

    clinic_id = appointment.clinic_id
    dur = (
        getattr(appointment, 'duration_minutes', None)
        or (appointment.appointment_type.duration_minutes if appointment.appointment_type else None)
        or 30
    )

    if request.method == 'POST':
        action = request.form.get('action', 'reschedule')
        open_reqs = (
            AppointmentRescheduleRequest.query
            .filter_by(appointment_id=appointment.id)
            .filter(AppointmentRescheduleRequest.status.in_(['Pending_Patient', 'Declined']))
            .all()
        )

        if action == 'decline':
            note = (request.form.get('response_note') or 'Patient declined proposed alternatives').strip()[:255]
            for req in open_reqs:
                req.status = 'Declined'
                req.patient_response_note = note
            log_activity('RESCHEDULE_DECLINED', 'Appointment', appointment.id, f'Declined reschedule alternatives: {note}')
            db.session.commit()
            flash('Your preference has been recorded. Our clinic staff will contact you to arrange a suitable time.', 'info')
            return redirect(url_for('appointments.view', id=appointment.id))

        new_doc_id = request.form.get('doctor_id', type=int) or appointment.doctor_id
        new_date_str = (request.form.get('appointment_date') or '').strip()
        new_time_str = (request.form.get('appointment_time') or '').strip()

        try:
            new_date = date.fromisoformat(new_date_str)
            new_time = None
            for fmt in ('%H:%M', '%H:%M:%S'):
                try:
                    new_time = datetime.strptime(new_time_str, fmt).time()
                    break
                except ValueError:
                    continue
            if not new_time:
                raise ValueError('Invalid time')
        except ValueError:
            flash('Please select a valid date and time slot.', 'danger')
            return redirect(url_for('appointments.reschedule_choice', id=appointment.id))

        target_doc = db.session.get(User, new_doc_id)
        if not target_doc or target_doc.is_deleted or not target_doc.is_active or target_doc.clinic_id != clinic_id:
            flash('Selected doctor is not available.', 'danger')
            return redirect(url_for('appointments.reschedule_choice', id=appointment.id))

        sched_warn, _ = check_doctor_schedule_status(clinic_id, target_doc, new_date, new_time, dur)
        if sched_warn:
            flash(sched_warn, 'danger')
            return redirect(url_for('appointments.reschedule_choice', id=appointment.id))

        if db.engine.dialect.name == 'postgresql':
            db.session.query(User.id).filter(User.id == target_doc.id).with_for_update().first()

        conflict = check_appointment_conflict(
            doctor_id=target_doc.id,
            appointment_date=new_date,
            appointment_time=new_time,
            duration_minutes=dur,
            room_id=appointment.room_id,
            pet_id=appointment.pet_id,
            clinic_id=clinic_id,
            exclude_appointment_id=appointment.id,
        )
        if conflict:
            flash(conflict, 'danger')
            return redirect(url_for('appointments.reschedule_choice', id=appointment.id))

        old_summary = f"Dr. {appointment.doctor_id} on {appointment.appointment_date} {appointment.appointment_time.strftime('%H:%M')}"
        start_at, end_at = compute_appointment_window(new_date, new_time, dur)
        appointment.doctor_id = target_doc.id
        appointment.appointment_date = new_date
        appointment.appointment_time = new_time
        appointment.start_at = start_at
        appointment.end_at = end_at
        appointment.needs_reassignment = False

        db.session.add(AppointmentStatusHistory(
            appointment_id=appointment.id,
            old_status=appointment.status,
            new_status=appointment.status,
            changed_by=current_user.id,
            notes=f"Rescheduled from {old_summary} to Dr. {target_doc.first_name} {target_doc.last_name} on {new_date} {new_time.strftime('%H:%M')}",
        ))
        for req in open_reqs:
            req.status = 'Resolved_By_Staff' if not is_pet_owner_only() else 'Rescheduled'
            req.resolved_by = current_user.id
            req.resolved_at = datetime.now(UTC)

        log_activity('RESCHEDULE', 'Appointment', appointment.id, f'Rescheduled appointment #{appointment.id} to doctor_id={target_doc.id} {new_date} {new_time}')
        db.session.commit()
        flash('Appointment rescheduled successfully!', 'success')
        return redirect(url_for('appointments.view', id=appointment.id))

    alternatives = get_unavailability_alternatives(
        clinic_id=clinic_id,
        doctor_id=appointment.doctor_id,
        target_date=appointment.appointment_date,
        appointment_type_id=appointment.appointment_type_id,
        target_time=appointment.appointment_time,
        duration_minutes=dur,
        exclude_appointment_id=appointment.id,
    )
    return render_template('appointments/reschedule_choice.html', appointment=appointment, alternatives=alternatives)


@appointments_bp.route('/unresolved-reschedules')
@login_required
@staff_required
def unresolved_reschedules():
    """Staff/Admin queue of appointments needing patient or staff reschedule resolution."""
    clinic_id = get_current_tenant_id()
    cases = (
        AppointmentRescheduleRequest.query
        .filter(
            AppointmentRescheduleRequest.clinic_id == clinic_id,
            AppointmentRescheduleRequest.status.in_(['Pending_Patient', 'Declined']),
        )
        .order_by(AppointmentRescheduleRequest.created_at.desc())
        .all()
    )
    apt_ids = [c.appointment_id for c in cases]
    email_status_map = {}
    if apt_ids:
        notifs = (
            PatientNotification.query
            .filter(
                PatientNotification.appointment_id.in_(apt_ids),
                PatientNotification.channel == 'email',
            )
            .order_by(PatientNotification.created_at.desc())
            .all()
        )
        for n in notifs:
            if n.appointment_id not in email_status_map:
                email_status_map[n.appointment_id] = n

    return render_template(
        'appointments/unresolved_reschedules.html',
        cases=cases,
        email_status_map=email_status_map,
    )


@appointments_bp.route('/notifications')
@login_required
def notifications():
    """In-app notification center for the logged-in user."""
    clinic_id = get_current_tenant_id()
    owner = getattr(current_user, 'owner_profile', None)
    q = PatientNotification.query.filter(
        PatientNotification.clinic_id == clinic_id,
        PatientNotification.channel == 'in_app',
    )
    if owner:
        q = q.filter((PatientNotification.user_id == current_user.id) | (PatientNotification.owner_id == owner.id))
    else:
        q = q.filter(PatientNotification.user_id == current_user.id)

    items = q.order_by(PatientNotification.created_at.desc()).limit(50).all()
    return render_template('appointments/notifications.html', notifications=items)


@appointments_bp.route('/notifications/<int:id>/read', methods=['POST'])
@login_required
def mark_notification_read(id):
    notif = db.session.get(PatientNotification, id)
    if not notif or notif.clinic_id != get_current_tenant_id():
        abort(404)
    owner = getattr(current_user, 'owner_profile', None)
    if notif.user_id != current_user.id and (not owner or notif.owner_id != owner.id):
        abort(403)
    notif.status = 'read'
    notif.read_at = datetime.now(UTC)
    db.session.commit()
    return redirect(url_for('appointments.notifications'))


@appointments_bp.route('/review-requests')
@login_required
def review_requests():
    """Post-visit Google review asks for completed visits (last 14 days).

    Honest by design: every completed visit is listed the same way, the
    message asks for an honest review, no rating gating, no incentives.
    Assisted WhatsApp click-to-chat from the clinic's own number.
    """
    from urllib.parse import quote

    from app.utils.tenant import get_current_clinic

    clinic = get_current_clinic()
    since = date.today() - timedelta(days=14)
    q = scope_pet_related_query(Appointment.query_active(), Appointment.pet_id)
    visits = (
        q.filter(Appointment.status == 'Completed',
                 Appointment.appointment_date >= since)
        .order_by(Appointment.appointment_date.desc()).all()
    )
    review_url = getattr(clinic, 'google_review_url', None)
    rows = []
    for visit in visits:
        owner = visit.pet.owner
        phone = ''.join(ch for ch in (owner.phone or '') if ch.isdigit())
        msg = (f"Assalamualaikum {owner.full_name}, {visit.pet.name} ki visit "
               f"ke liye shukriya. Agar waqt mile to Google par apna honest "
               f"review zaroor dein: {review_url} [REVIEW]")
        rows.append({
            'visit': visit,
            'wa_url': f"https://wa.me/{phone}?text={quote(msg)}"
                      if phone and review_url else None,
        })
    return render_template('appointments/review_requests.html',
                           rows=rows, review_url=review_url)


@appointments_bp.route('/no-show-followups')
@login_required
def no_show_followups():
    """No-show follow-up worklist (last 14 days).

    Assisted WhatsApp only, same pattern as recalls/reviews: one click
    opens click-to-chat to the owner's number with a polite rebook
    message tagged [NOSHOW]. No bulk/automated sending, no blame tone.
    """
    from urllib.parse import quote

    since = date.today() - timedelta(days=14)
    q = scope_pet_related_query(Appointment.query_active(), Appointment.pet_id)
    visits = (
        q.filter(Appointment.status == 'No-Show',
                 Appointment.appointment_date >= since)
        .order_by(Appointment.appointment_date.desc()).all()
    )
    rows = []
    for visit in visits:
        owner = visit.pet.owner
        phone = ''.join(ch for ch in (owner.phone or '') if ch.isdigit())
        msg = (f"Assalamualaikum {owner.full_name}, {visit.pet.name} ki "
               f"appointment miss ho gayi thi. Koi baat nahi — jab waqt "
               f"mile reply karke dobara book kar lein, hum slot rakh "
               f"denge. [NOSHOW]")
        rows.append({
            'visit': visit,
            'wa_url': f"https://wa.me/{phone}?text={quote(msg)}" if phone else None,
        })
    return render_template('appointments/no_show_followups.html', rows=rows)
