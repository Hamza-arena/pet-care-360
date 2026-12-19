from datetime import date, timedelta
from decimal import Decimal

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func

from app.extensions import db, limiter
from app.forms.public import ContactForm
from app.models import (
    Appointment,
    AppointmentRescheduleRequest,
    AppointmentType,
    Clinic,
    ClinicService,
    DoctorSchedule,
    Invoice,
    LabOrder,
    MedicalRecord,
    Medicine,
    MedicineBatch,
    Owner,
    PatientNotification,
    Payment,
    Pet,
    QueueToken,
    User,
    VaccinationRecord,
    log_activity,
)
from app.public_demo import AREAS, DEMO_CLINICS, DEMO_NOTICE, demo_clinic_by_slug, slugify
from app.utils.display import person_initials, strip_dr_prefix
from app.utils.tenant import get_current_clinic, tenant_filter

dashboard_bp = Blueprint('dashboard', __name__)

_DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']


def _schedule_label(schedules):
    """'Mon–Fri 9:00 AM–5:00 PM · Sat 10:00 AM–2:00 PM' from DoctorSchedule rows."""
    if not schedules:
        return ''
    by_time = {}
    for sched in sorted(schedules, key=lambda s: s.day_of_week):
        key = (sched.start_time, sched.end_time)
        by_time.setdefault(key, []).append(sched.day_of_week)
    parts = []
    for (start, end), days in by_time.items():
        days = sorted(set(days))
        # Collapse consecutive day runs, e.g. [0,1,2,3,4] -> Mon–Fri
        runs = []
        run_start = prev = days[0]
        for day in days[1:]:
            if day == prev + 1:
                prev = day
            else:
                runs.append((run_start, prev))
                run_start = prev = day
        runs.append((run_start, prev))
        day_label = ', '.join(
            _DAY_NAMES[a] if a == b else f'{_DAY_NAMES[a]}–{_DAY_NAMES[b]}'
            for a, b in runs
        )
        parts.append(
            f"{day_label} {start.strftime('%-I:%M %p')}–{end.strftime('%-I:%M %p')}"
        )
    return ' · '.join(parts)


def _render_public_landing(contact_form=None, clinic=None):
    """Render the public clinic landing page using real database clinic, service, and team data."""
    if clinic is None:
        clinic = get_current_clinic() or Clinic.query.filter_by(is_active=True, deleted_at=None).first()
    services = []
    appointment_types = []
    team_members = []

    if clinic:
        services = (
            ClinicService.query_active()
            .filter(
                ClinicService.clinic_id == clinic.id,
                ClinicService.is_active.is_(True),
            )
            .order_by(ClinicService.category.asc(), ClinicService.name.asc())
            .all()
        )
        appointment_types = (
            AppointmentType.query.filter(
                AppointmentType.deleted_at.is_(None),
            )
            .order_by(AppointmentType.name.asc())
            .all()
        )
        users = (
            User.query.options(db.joinedload(User.staff_profile))
            .filter(
                User.clinic_id == clinic.id,
                User.is_active.is_(True),
                User.deleted_at.is_(None),
            )
            .order_by(User.first_name.asc(), User.last_name.asc())
            .all()
        )
        schedules_by_doctor = {}
        for sched in (
            DoctorSchedule.query.filter(
                DoctorSchedule.clinic_id == clinic.id,
                DoctorSchedule.is_available.is_(True),
                DoctorSchedule.deleted_at.is_(None),
            ).all()
        ):
            schedules_by_doctor.setdefault(sched.doctor_id, []).append(sched)

        # Doctors first, then clinical/support staff, receptionist last.
        role_rank = {'Doctor': 0, 'Nurse': 1, 'Pharmacist': 1, 'Staff': 2, 'Receptionist': 2}
        for u in users:
            role_names = [r.name for r in u.roles]
            if any(r in role_rank for r in role_names):
                category = 'doctor' if 'Doctor' in role_names else 'staff'
                display_role = 'Veterinary Doctor' if category == 'doctor' else next(
                    (r for r in role_names if r in ('Nurse', 'Pharmacist', 'Receptionist', 'Staff')),
                    'Clinic Staff',
                )
                prof = u.staff_profile
                fee = prof.consultation_fee if prof else None
                team_members.append({
                    'user': u,
                    'profile': prof,
                    'category': category,
                    'display_role': display_role,
                    'full_name': strip_dr_prefix(
                        f"{u.first_name or ''} {u.last_name or ''}".strip() or u.username
                    ),
                    'initials': person_initials(u.first_name, u.last_name, u.username),
                    'photo_filename': prof.photo_filename if prof else None,
                    'fee_label': (
                        f"{clinic.currency or 'PKR'} {fee:,.0f}"
                        if category == 'doctor' and fee and fee > 0 else ''
                    ),
                    'schedule_label': (
                        _schedule_label(schedules_by_doctor.get(u.id, []))
                        if category == 'doctor' else ''
                    ),
                    'book_url': (
                        url_for('appointments.create', clinic_id=clinic.id, doctor_id=u.id)
                        if category == 'doctor'
                        else url_for('appointments.create', clinic_id=clinic.id)
                    ),
                    '_rank': min(role_rank[r] for r in role_names if r in role_rank),
                })
        team_members.sort(key=lambda m: (m['_rank'], m['full_name'].lower()))
        for member in team_members:
            member.pop('_rank', None)

    if contact_form is None:
        contact_form = ContactForm()

    return render_template(
        'landing/index.html',
        clinic=clinic,
        services=services,
        appointment_types=appointment_types,
        team_members=team_members,
        contact_form=contact_form,
        clinic_slug=_clinic_public_slug(clinic) if clinic else None,
    )



def _clinic_public_slug(clinic):
    """Public profile slug (name-based, stable for existing links)."""
    return slugify(clinic.name)


def _real_clinic_listings():
    """Bookable real clinics that have coordinates, in demo-card shape.

    Clinics without coordinates are excluded (no fake pins). Services
    come from the clinic's own active ClinicService categories; hours
    only from configured working/opening times.
    """
    clinics = (
        Clinic.query.filter(
            Clinic.is_active.is_(True),
            Clinic.deleted_at.is_(None),
            Clinic.latitude.isnot(None),
            Clinic.longitude.isnot(None),
        )
        .order_by(Clinic.name.asc())
        .all()
    )
    if not clinics:
        return []
    services_by_clinic = {}
    for svc in (
        ClinicService.query.filter(
            ClinicService.clinic_id.in_([c.id for c in clinics]),
            ClinicService.is_active.is_(True),
            ClinicService.deleted_at.is_(None),
        ).all()
    ):
        services_by_clinic.setdefault(svc.clinic_id, set()).add(svc.category)

    listings = []
    for clinic in clinics:
        opens = clinic.working_hours_start or clinic.opening_time
        closes = clinic.working_hours_end or clinic.closing_time
        if opens and closes:
            hours_label = f"{opens.strftime('%-I:%M %p')} \u2013 {closes.strftime('%-I:%M %p')}"
            open_hour, close_hour = opens.hour, closes.hour
        else:
            hours_label = "Call for timings"
            open_hour = close_hour = None
        listings.append({
            "slug": _clinic_public_slug(clinic),
            "clinic_id": clinic.id,
            "is_demo": False,
            "name": clinic.name,
            "area": clinic.address or clinic.city or "",
            "city": clinic.city or "",
            "address": clinic.address or "",
            "lat": clinic.latitude,
            "lng": clinic.longitude,
            "phone": clinic.phone or "",
            "hours_label": hours_label,
            "open_hour": open_hour,
            "close_hour": close_hour,
            "emergency_24_7": False,
            "services": sorted(services_by_clinic.get(clinic.id, [])),
            "bookable": True,
            "badge": "Bookable clinic",
            "book_url": url_for("appointments.create", clinic_id=clinic.id),
            "blurb": "",
        })
    return listings


@dashboard_bp.route('/')
def index():
    if not current_user.is_authenticated:
        clinic = get_current_clinic() or Clinic.query.filter_by(is_active=True, deleted_at=None).first()
        return render_template(
            'public/home.html',
            demo_clinics=DEMO_CLINICS[:3],
            demo_notice=DEMO_NOTICE,
            clinic=clinic,
            clinic_slug=_clinic_public_slug(clinic) if clinic else None,
        )
    return _render_authenticated_dashboard()


@dashboard_bp.route('/find-a-clinic')
@limiter.limit('60 per minute')
def find_a_clinic():
    """Public clinic discovery: real bookable clinics (with coordinates)
    first, then clearly-labelled demo listings."""
    demo = [dict(c, is_demo=True) for c in DEMO_CLINICS]
    return render_template(
        'public/find_clinic.html',
        clinics=_real_clinic_listings() + demo,
        areas=AREAS,
        demo_notice=DEMO_NOTICE,
    )


@dashboard_bp.route('/clinics/<slug>')
@limiter.limit('60 per minute')
def clinic_profile(slug):
    """Public profile for one clinic.

    The configured clinic keeps its full landing content here; demo
    listings get the standard profile layout. Unknown slugs 404.
    """
    demo = demo_clinic_by_slug(slug)
    if demo:
        return render_template(
            'public/clinic_profile.html', clinic=demo, demo_notice=DEMO_NOTICE
        )
    # Real clinic by name slug; "<name-slug>-<id>" also accepted.
    clinic = None
    tail = slug.rsplit('-', 1)[-1]
    if tail.isdigit():
        candidate = db.session.get(Clinic, int(tail))
        if (candidate and candidate.is_active and candidate.deleted_at is None
                and slug == f"{slugify(candidate.name)}-{candidate.id}"):
            clinic = candidate
    if clinic is None:
        for candidate in Clinic.query.filter_by(
                is_active=True, deleted_at=None).order_by(Clinic.id.asc()).all():
            if slugify(candidate.name) == slug:
                clinic = candidate
                break
    if clinic:
        return _render_public_landing(clinic=clinic)
    abort(404)


@dashboard_bp.route('/dashboard')
@login_required
def dashboard_home():
    return _render_authenticated_dashboard()


@dashboard_bp.route('/contact', methods=['POST'])
@limiter.limit('10 per minute')
def contact_submit():
    form = ContactForm()
    if form.validate_on_submit():
        clinic = get_current_clinic() or Clinic.query.filter_by(is_active=True, deleted_at=None).first()
        detail = (
            f"Public contact inquiry from {form.name.data.strip()} "
            f"({form.email.data.strip()}"
            f"{', ' + form.phone.data.strip() if form.phone.data and form.phone.data.strip() else ''}): "
            f"[{form.subject.data.strip()}] {form.message.data.strip()[:300]}"
        )
        log_activity('CONTACT_INQUIRY', 'Clinic', clinic.id if clinic else None, detail)
        db.session.commit()
        flash('Thank you for contacting us! Our clinic team will reply to you shortly.', 'success')
        target = url_for('dashboard.clinic_profile', slug=_clinic_public_slug(clinic)) if clinic else url_for('dashboard.index')
        return redirect(target + '#contact')

    flash('Please check the highlighted fields in the contact form and try again.', 'danger')
    return _render_public_landing(contact_form=form), 400


def _render_authenticated_dashboard():
    today = date.today()

    # Persona 1: User / Pet Owner Client Portal
    if current_user.has_role('User'):
        owner = current_user.owner_profile
        pets = [p for p in owner.pets if not p.is_deleted] if owner else []
        pet_ids = [p.id for p in pets]

        upcoming_appointments = []
        medical_records = []
        invoices = []

        if pet_ids:
            upcoming_appointments = (
                tenant_filter(Appointment.query_active(), Appointment)
                .options(
                    db.joinedload(Appointment.pet),
                    db.joinedload(Appointment.doctor),
                )
                .filter(Appointment.pet_id.in_(pet_ids))
                .order_by(Appointment.appointment_date.desc(), Appointment.appointment_time.desc())
                .limit(10)
                .all()
            )
            medical_records = (
                tenant_filter(MedicalRecord.query_active(), MedicalRecord)
                .options(
                    db.joinedload(MedicalRecord.pet),
                    db.joinedload(MedicalRecord.doctor),
                )
                .filter(MedicalRecord.pet_id.in_(pet_ids))
                .order_by(MedicalRecord.visit_date.desc())
                .limit(10)
                .all()
            )

        if owner:
            invoices = (
                tenant_filter(Invoice.query_active(), Invoice)
                .filter(Invoice.owner_id == owner.id)
                .order_by(Invoice.created_at.desc())
                .limit(10)
                .all()
            )

        unread_notifications = (
            PatientNotification.query
            .filter(
                PatientNotification.channel == 'in_app',
                PatientNotification.status != 'read',
                (PatientNotification.user_id == current_user.id)
                | (PatientNotification.owner_id == (owner.id if owner else -1)),
            )
            .order_by(PatientNotification.created_at.desc())
            .limit(5)
            .all()
        )
        pending_reschedules = (
            AppointmentRescheduleRequest.query
            .filter(
                AppointmentRescheduleRequest.appointment_id.in_([a.id for a in upcoming_appointments]),
                AppointmentRescheduleRequest.status == 'Pending_Patient',
            )
            .all()
        ) if upcoming_appointments else []

        return render_template(
            'dashboard/user_portal.html',
            owner=owner,
            pets=pets,
            upcoming_appointments=upcoming_appointments,
            medical_records=medical_records,
            invoices=invoices,
            unread_notifications=unread_notifications,
            pending_reschedules=pending_reschedules,
        )

    # Core Metric Counters (tenant-scoped)
    total_pets = tenant_filter(Pet.query_active(), Pet).count()
    total_owners = tenant_filter(Owner.query_active(), Owner).count()

    # Today's appointments with eager loading (preventing N+1 queries in template)
    today_appointments = (
        tenant_filter(Appointment.query_active(), Appointment)
        .options(
            db.joinedload(Appointment.pet).joinedload(Pet.owner),
            db.joinedload(Appointment.pet).joinedload(Pet.species),
            db.joinedload(Appointment.doctor),
            db.joinedload(Appointment.appointment_type),
            db.joinedload(Appointment.queue_token),
        )
        .filter(Appointment.appointment_date == today)
        .order_by(Appointment.appointment_time.asc())
        .all()
    )

    # Pending Lab Orders
    pending_labs = tenant_filter(
        LabOrder.query_active().filter(LabOrder.status.in_(['Pending', 'Sample-Collected'])),
        LabOrder,
    ).count()

    # Low stock alerts - single optimized SQL aggregate query joining batches (eliminating N+1)
    batches_subq = (
        db.session.query(
            MedicineBatch.medicine_id,
            func.coalesce(func.sum(MedicineBatch.quantity_remaining), 0).label('total_qty'),
        )
        .filter(MedicineBatch.deleted_at.is_(None))
        .group_by(MedicineBatch.medicine_id)
        .subquery()
    )

    low_stock_rows = (
        tenant_filter(Medicine.query_active(), Medicine)
        .outerjoin(batches_subq, Medicine.id == batches_subq.c.medicine_id)
        .filter(Medicine.minimum_stock > 0)
        .filter(func.coalesce(batches_subq.c.total_qty, 0) <= Medicine.minimum_stock)
        .add_columns(func.coalesce(batches_subq.c.total_qty, 0).label('qty'))
        .all()
    )
    alert_medicines = [{'med': row[0], 'qty': int(row[1])} for row in low_stock_rows]

    # Recent Medical Visits with eager loaded pet and doctor
    recent_records = (
        tenant_filter(MedicalRecord.query_active(), MedicalRecord)
        .options(
            db.joinedload(MedicalRecord.pet).joinedload(Pet.owner),
            db.joinedload(MedicalRecord.doctor),
        )
        .order_by(MedicalRecord.visit_date.desc())
        .limit(6)
        .all()
    )

    # Payments actually received today (completed Payment rows dated today,
    # scoped to this clinic through their invoice). A paid invoice with no
    # payment recorded today correctly contributes 0 here.
    revenue_query = (
        db.session.query(func.coalesce(func.sum(Payment.amount), Decimal('0.00')))
        .join(Invoice, Payment.invoice_id == Invoice.id)
        .filter(Payment.deleted_at.is_(None))
        .filter(Payment.status == 'Completed')
        .filter(func.date(Payment.payment_date) == today)
    )
    revenue_today = tenant_filter(revenue_query, Invoice).scalar() or Decimal('0.00')

    unpaid_invoices_count = tenant_filter(
        Invoice.query_active().filter(Invoice.status.in_(['Draft', 'Unpaid', 'Partially-Paid'])),
        Invoice,
    ).count()

    # Active queue tokens for today. Tokens are created as 'Waiting' and move
    # to 'Serving' in consultation ('Issued'/'Called' are legacy spellings).
    queue_tokens = (
        tenant_filter(QueueToken.query, QueueToken)
        .options(
            db.joinedload(QueueToken.appointment).joinedload(Appointment.pet).joinedload(Pet.owner)
        )
        .join(Appointment, QueueToken.appointment_id == Appointment.id)
        .filter(Appointment.appointment_date == today)
        .filter(Appointment.status.notin_(['Cancelled', 'No-Show', 'Completed']))
        .filter(QueueToken.status.in_(['Waiting', 'Serving', 'Issued', 'Called']))
        .order_by(QueueToken.issued_at.asc())
        .all()
    )
    waiting_tokens = [qt for qt in queue_tokens if qt.status in ('Waiting', 'Issued')]

    # Upcoming vaccinations due within 14 days
    upcoming_vaccinations = (
        tenant_filter(VaccinationRecord.query_active(), VaccinationRecord)
        .options(
            db.joinedload(VaccinationRecord.pet).joinedload(Pet.owner),
            db.joinedload(VaccinationRecord.doctor),
        )
        .filter(VaccinationRecord.next_due_date >= today)
        .filter(VaccinationRecord.next_due_date <= today + timedelta(days=14))
        .order_by(VaccinationRecord.next_due_date.asc())
        .limit(6)
        .all()
    )

    # Persona 2: Doctor Cockpit
    if current_user.has_role('Doctor'):
        doc_today_appointments = [
            a for a in today_appointments
            if a.doctor_id == current_user.id and a.status not in ('Cancelled', 'No-Show')
        ]
        doc_queue_tokens = [
            qt for qt in queue_tokens
            if qt.appointment and qt.appointment.doctor_id == current_user.id
        ]
        doc_waiting_count = sum(
            1 for qt in doc_queue_tokens if qt.status in ('Waiting', 'Issued')
        )

        doc_recent_records = (
            tenant_filter(MedicalRecord.query_active(), MedicalRecord)
            .options(
                db.joinedload(MedicalRecord.pet),
                db.joinedload(MedicalRecord.doctor),
            )
            .filter(MedicalRecord.doctor_id == current_user.id)
            .order_by(MedicalRecord.visit_date.desc())
            .limit(6)
            .all()
        )

        return render_template(
            'dashboard/doctor_dashboard.html',
            today_date=today,
            today_appointments=doc_today_appointments,
            queue_tokens=doc_queue_tokens,
            waiting_count=doc_waiting_count,
            pending_labs=pending_labs,
            recent_records=doc_recent_records,
            upcoming_vaccinations=upcoming_vaccinations,
        )

    # Persona 3: Staff / Receptionist Cockpit
    if current_user.has_role('Staff') or current_user.has_role('Receptionist'):
        active_today = [a for a in today_appointments if a.status not in ('Cancelled', 'No-Show')]
        unresolved_reschedules_count = tenant_filter(
            AppointmentRescheduleRequest.query.filter(
                AppointmentRescheduleRequest.status.in_(['Pending_Patient', 'Declined'])
            ),
            AppointmentRescheduleRequest,
        ).count()
        return render_template(
            'dashboard/staff_dashboard.html',
            today_date=today,
            today_appointments=active_today,
            today_appointments_count=len(active_today),
            queue_tokens=queue_tokens,
            waiting_count=len(waiting_tokens),
            unpaid_invoices_count=unpaid_invoices_count,
            alert_medicines=alert_medicines,
            upcoming_vaccinations=upcoming_vaccinations,
            unresolved_reschedules_count=unresolved_reschedules_count,
        )

    # Persona 4: Admin Executive Overview (Default)
    return render_template(
        'dashboard/index.html',
        total_pets=total_pets,
        total_owners=total_owners,
        today_appointments=today_appointments,
        today_appointments_count=len(today_appointments),
        pending_labs=pending_labs,
        alert_medicines=alert_medicines,
        recent_records=recent_records,
        revenue_today=revenue_today,
        unpaid_invoices_count=unpaid_invoices_count,
        today_date=today,
        upcoming_vaccinations=upcoming_vaccinations,
    )



@dashboard_bp.route('/search')
@login_required
def search():
    q = request.args.get('q', '').strip()
    if not q:
        return render_template('dashboard/search.html', q=q, owners=[], pets=[])

    search_filter = f"%{q}%"
    owners = (
        tenant_filter(Owner.query_active(), Owner)
        .filter(
            (Owner.first_name.ilike(search_filter))
            | (Owner.last_name.ilike(search_filter))
            | (Owner.phone.ilike(search_filter))
            | (Owner.email.ilike(search_filter))
        )
        .limit(20)
        .all()
    )

    pets = (
        tenant_filter(Pet.query_active(), Pet)
        .filter(
            (Pet.name.ilike(search_filter))
            | (Pet.microchip_number.ilike(search_filter))
            | (Pet.color.ilike(search_filter))
        )
        .limit(20)
        .all()
    )

    return render_template('dashboard/search.html', q=q, owners=owners, pets=pets)

