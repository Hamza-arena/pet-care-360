import csv
import io
try:
    from datetime import UTC, date, datetime, time
except ImportError:
    from datetime import date, datetime, time, timezone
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

from app.extensions import db
from app.forms.appointments import AppointmentForm, StatusUpdateForm
from app.forms.fields import hydrate_lookup_choice, resolve_tenant_record
from app.services.charges import cancel_pending_charge, create_charge_from_appointment
from app.models import (
    Appointment,
    AppointmentStatusHistory,
    AppointmentType,
    Clinic,
    DoctorSchedule,
    Pet,
    QueueToken,
    User,
    log_activity,
)
from app.utils.appointments import check_appointment_conflict
from app.utils.decorators import staff_required
from app.utils.staff import get_doctor_choices, weekday_name
from app.utils.tenant import assert_tenant_access, get_current_tenant_id, tenant_filter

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
        # Retrieve all appointments for current month view
        cal_query = tenant_filter(Appointment.query_active(), Appointment)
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


@appointments_bp.route('/walk-in', methods=['GET', 'POST'])
@login_required
@staff_required
def walk_in():
    form = AppointmentForm()
    hydrate_lookup_choice(form.pet_id, Pet, lambda p: f"{p.name} ({p.species.name})")
    form.doctor_id.choices = get_doctor_choices()
    clinics = Clinic.query_active().all()
    form.clinic_id.choices = [(c.id, c.name) for c in clinics]

    types = AppointmentType.query_active().all()
    if not types:
        types = [
            AppointmentType(name='Routine Consultation', duration_minutes=30, base_fee=1500.00),
            AppointmentType(name='Walk-in Emergency Intake', duration_minutes=30, base_fee=2000.00),
        ]
        db.session.add_all(types)
        db.session.commit()
    form.appointment_type_id.choices = [(t.id, f"{t.name} (PKR {t.base_fee:.2f})") for t in types]

    if request.method == 'GET':
        now = datetime.now()
        form.appointment_date.data = date.today()
        form.appointment_time.data = time(now.hour, now.minute)
        form.reason.data = 'Walk-in consultation'

    if form.validate_on_submit():
        pet = resolve_tenant_record(Pet, form.pet_id.data)
        if not pet:
            flash('Selected pet was not found or access denied.', 'danger')
            return render_template('appointments/form.html', form=form, title='Walk-in Patient Quick Intake'), 403
        apt = Appointment(
            pet_id=pet.id,
            doctor_id=form.doctor_id.data,
            clinic_id=get_current_tenant_id() or form.clinic_id.data,
            appointment_type_id=form.appointment_type_id.data,
            appointment_date=form.appointment_date.data,
            appointment_time=form.appointment_time.data,
            reason=form.reason.data or 'Walk-in consultation',
            notes=form.notes.data,
            status='Checked-In',
            created_by=current_user.id
        )
        db.session.add(apt)
        db.session.flush()

        today = date.today()
        daily_count = Appointment.query.filter_by(clinic_id=apt.clinic_id, appointment_date=today).count()
        token_num = f"T-{daily_count:02d}"
        queue_token = QueueToken(
            appointment_id=apt.id,
            token_number=token_num,
            status='Waiting'
        )
        db.session.add(queue_token)
        log_activity('CREATE', 'Appointment', apt.id, f'Walk-in registered for Pet #{apt.pet_id} with token {token_num}')
        db.session.commit()

        flash(f'Walk-in patient checked in successfully! Assigned Queue Token: {token_num}', 'success')
        return redirect(url_for('appointments.view', id=apt.id))

    return render_template('appointments/form.html', form=form, title='Walk-in Patient Quick Intake')



@appointments_bp.route('/new', methods=['GET', 'POST'])
@login_required
@staff_required
def create():
    form = AppointmentForm()

    # Load small reference lists; pet_id is backed by /lookup/pet
    form.doctor_id.choices = get_doctor_choices()

    form.clinic_id.choices = [(c.id, c.name) for c in Clinic.query_active().all()]
    form.appointment_type_id.choices = [(t.id, f"{t.name} (PKR {t.base_fee:.2f})") for t in AppointmentType.query_active().all()]

    # Pre-select pet if passed in query param
    pre_pet = request.args.get('pet_id', type=int)
    if pre_pet and request.method == 'GET':
        form.pet_id.data = pre_pet

    hydrate_lookup_choice(form.pet_id, Pet, lambda p: f"{p.name} ({p.species.name})")

    if form.validate_on_submit():
        pet = resolve_tenant_record(Pet, form.pet_id.data)
        if not pet:
            flash('Selected pet was not found or access denied.', 'danger')
            return render_template('appointments/form.html', form=form, title='Book New Appointment'), 403
        apt_type = db.session.get(AppointmentType, form.appointment_type_id.data)
        duration = apt_type.duration_minutes if apt_type else 30
        conflict = check_appointment_conflict(
            doctor_id=form.doctor_id.data,
            appointment_date=form.appointment_date.data,
            appointment_time=form.appointment_time.data,
            duration_minutes=duration,
        )
        if conflict:
            abort(400, description=conflict)

        appointment = Appointment(
            pet_id=pet.id,
            doctor_id=form.doctor_id.data,
            clinic_id=get_current_tenant_id() or form.clinic_id.data,
            appointment_type_id=form.appointment_type_id.data,
            appointment_date=form.appointment_date.data,
            appointment_time=form.appointment_time.data,
            reason=form.reason.data,
            notes=form.notes.data,
            status='Scheduled',
            created_by=current_user.id
        )
        db.session.add(appointment)
        db.session.flush()

        # Generate Queue Token for the day
        count_today = QueueToken.query.filter(
            db.func.date(QueueToken.issued_at) == appointment.appointment_date
        ).count()
        token_num = f"Q-{(count_today + 1):03d}"

        token = QueueToken(
            appointment_id=appointment.id,
            token_number=token_num,
            status='Waiting'
        )
        db.session.add(token)

        # Record Initial Status History
        history = AppointmentStatusHistory(
            appointment_id=appointment.id,
            old_status=None,
            new_status='Scheduled',
            changed_by=current_user.id,
            notes='Initial appointment scheduled'
        )
        db.session.add(history)

        log_activity('CREATE', 'Appointment', appointment.id, f'Booked appointment for pet ID {appointment.pet_id} with Dr. ID {appointment.doctor_id}')
        db.session.commit()

        flash(f'Appointment booked successfully! Queue Token #{token_num} issued.', 'success')
        return redirect(url_for('appointments.view', id=appointment.id))

    return render_template('appointments/form.html', form=form, title='Book New Appointment')


@appointments_bp.route('/<int:id>')
@login_required
def view(id):
    appointment = Appointment.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(appointment)
    status_form = StatusUpdateForm()
    status_form.new_status.data = appointment.status
    return render_template('appointments/view.html', appointment=appointment, status_form=status_form)


@appointments_bp.route('/<int:id>/edit', methods=['GET', 'POST'])
@login_required
@staff_required
def edit(id):
    appointment = Appointment.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(appointment)
    form = AppointmentForm(obj=appointment)

    hydrate_lookup_choice(form.pet_id, Pet, lambda p: f"{p.name} ({p.species.name})", appointment.pet_id)
    form.doctor_id.choices = get_doctor_choices()
    form.clinic_id.choices = [(c.id, c.name) for c in Clinic.query_active().all()]
    form.appointment_type_id.choices = [(t.id, f"{t.name} (PKR {t.base_fee:.2f})") for t in AppointmentType.query_active().all()]

    if form.validate_on_submit():
        pet = resolve_tenant_record(Pet, form.pet_id.data)
        if not pet:
            flash('Selected pet was not found or access denied.', 'danger')
            return render_template('appointments/form.html', form=form, title=f'Reschedule Appointment #{appointment.id}', appointment=appointment), 403
        apt_type = db.session.get(AppointmentType, form.appointment_type_id.data)
        duration = apt_type.duration_minutes if apt_type else 30
        conflict = check_appointment_conflict(
            doctor_id=form.doctor_id.data,
            appointment_date=form.appointment_date.data,
            appointment_time=form.appointment_time.data,
            duration_minutes=duration,
            exclude_appointment_id=appointment.id,
        )
        if conflict:
            abort(400, description=conflict)

        appointment.pet_id = pet.id
        appointment.doctor_id = form.doctor_id.data
        appointment.appointment_type_id = form.appointment_type_id.data
        appointment.appointment_date = form.appointment_date.data
        appointment.appointment_time = form.appointment_time.data
        appointment.reason = form.reason.data
        appointment.notes = form.notes.data

        log_activity('UPDATE', 'Appointment', appointment.id, f'Rescheduled appointment #{appointment.id}')
        db.session.commit()
        flash(f'Appointment #{appointment.id} updated successfully.', 'success')
        return redirect(url_for('appointments.view', id=appointment.id))

    return render_template('appointments/form.html', form=form, title=f'Reschedule Appointment #{appointment.id}', appointment=appointment)


@appointments_bp.route('/<int:id>/cancel', methods=['POST'])
@login_required
@staff_required
def cancel(id):
    appointment = Appointment.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(appointment)
    old_stat = appointment.status
    appointment.status = 'Cancelled'

    if appointment.queue_token:
        appointment.queue_token.status = 'Cancelled'

    history = AppointmentStatusHistory(
        appointment_id=appointment.id,
        old_status=old_stat,
        new_status='Cancelled',
        changed_by=current_user.id,
        notes=request.form.get('notes', 'Cancelled by staff'),
    )
    db.session.add(history)
    cancel_pending_charge('Appointment', appointment.id, clinic_id=appointment.clinic_id)
    log_activity('UPDATE', 'Appointment', appointment.id, f'Cancelled appointment #{appointment.id}')
    db.session.commit()

    flash(f'Appointment #{appointment.id} has been cancelled.', 'info')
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
@staff_required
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

    shifts = (
        DoctorSchedule.query
        .filter(
            DoctorSchedule.clinic_id == clinic_id,
            DoctorSchedule.doctor_id == doctor_id,
            DoctorSchedule.day_of_week == target_date.weekday(),
            DoctorSchedule.is_available.is_(True),
            DoctorSchedule.deleted_at.is_(None),
        )
        .order_by(DoctorSchedule.start_time)
        .all()
    )

    doc_label = f'Dr. {doctor.first_name} {doctor.last_name}'
    day_label = weekday_name(target_date.weekday())
    if not shifts:
        return jsonify({
            'warning': f'{doc_label} has no available shift on {day_label}. You can still override and book.'
        })

    if target_time is not None:
        in_shift = any(s.start_time <= target_time <= s.end_time for s in shifts)
        if not in_shift:
            windows = ', '.join(f"{s.start_time.strftime('%I:%M %p')}-{s.end_time.strftime('%I:%M %p')}" for s in shifts)
            return jsonify({
                'warning': f'Selected time is outside {doc_label}\'s {day_label} shift ({windows}). You can still override and book.'
            })

    max_cap = sum((s.max_appointments or 0) for s in shifts)
    if max_cap > 0:
        booked = (
            Appointment.query_active()
            .filter(
                Appointment.clinic_id == clinic_id,
                Appointment.doctor_id == doctor_id,
                Appointment.appointment_date == target_date,
                Appointment.status != 'Cancelled',
            )
            .count()
        )
        if booked >= max_cap:
            return jsonify({
                'warning': f'{doc_label} has reached daily capacity ({booked}/{max_cap}) on {target_date.isoformat()}. You can still override and book.'
            })

    return jsonify({'warning': None})

