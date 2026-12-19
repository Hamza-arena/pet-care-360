import hmac
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from flask import (
    Blueprint, abort, current_app, flash, jsonify, redirect, render_template,
    request, url_for,
)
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
    DoctorLeave,
    DoctorSchedule,
    DoctorScheduleException,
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
    Role,
    User,
    UserRole,
    DewormingRecord,
    VaccinationRecord,
    VaccinationReminder,
    log_activity,
)
from app.public_demo import AREAS, DEMO_CLINICS, DEMO_NOTICE, demo_clinic_by_slug, slugify
from app.utils.display import doctor_display_name, person_initials, strip_dr_prefix


def _fmt_time(value):
    """12-hour time like 9:00 AM, portable across Linux and Windows."""
    hour = value.hour % 12 or 12
    suffix = "AM" if value.hour < 12 else "PM"
    return f"{hour}:{value.minute:02d} {suffix}"
from app.utils.tenant import get_current_clinic, get_current_tenant_id, tenant_filter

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
            f"{day_label} {_fmt_time(start)}–{_fmt_time(end)}"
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
            hours_label = f"{_fmt_time(opens)} \u2013 {_fmt_time(closes)}"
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
            "emergency_24_7": bool(clinic.emergency_24_7),
            "species_served": clinic.species_served or "both",
            "services": sorted(services_by_clinic.get(clinic.id, [])),
            "bookable": True,
            "badge": "Verified · Bookable",
            "book_url": url_for("appointments.create", clinic_id=clinic.id),
            "blurb": "",
        })
    return listings


@dashboard_bp.route('/')
def index():
    if not current_user.is_authenticated:
        clinic = get_current_clinic() or Clinic.query.filter_by(is_active=True, deleted_at=None).first()
        # Landing page embeds the same clinic map as /find-a-clinic:
        # one data source (real bookable clinics first, then clearly
        # labelled demo listings) so the two surfaces never drift.
        demo = [dict(c, is_demo=True) for c in DEMO_CLINICS]
        return render_template(
            'public/home.html',
            clinics=_real_clinic_listings() + demo,
            areas=AREAS,
            demo_notice=DEMO_NOTICE,
            clinic=clinic,
            clinic_slug=_clinic_public_slug(clinic) if clinic else None,
        )
    return _render_authenticated_dashboard()


@dashboard_bp.route('/robots.txt')
def robots_txt():
    """Public pages indexable; app/admin areas kept out of search."""
    body = (
        "User-agent: *\n"
        "Allow: /$\nAllow: /find-a-clinic\nAllow: /clinics/\n"
        "Allow: /for-clinics\nAllow: /pricing\n"
        "Disallow: /dashboard\nDisallow: /admin\nDisallow: /auth/\n"
        "Disallow: /api/\n"
        f"Sitemap: {url_for('dashboard.sitemap_xml', _external=True)}\n"
    )
    return current_app.response_class(body, mimetype='text/plain')


@dashboard_bp.route('/sitemap.xml')
def sitemap_xml():
    """Sitemap of public marketing pages + real clinic profiles only.
    Demo listings are excluded so search engines never index sample data."""
    urls = [
        url_for('dashboard.index', _external=True),
        url_for('dashboard.find_a_clinic', _external=True),
        url_for('saas.for_clinics', _external=True),
        url_for('saas.pricing', _external=True),
    ]
    for clinic in Clinic.query.filter(
            Clinic.is_active.is_(True), Clinic.deleted_at.is_(None),
            Clinic.latitude.isnot(None), Clinic.longitude.isnot(None)).all():
        urls.append(url_for('dashboard.clinic_profile',
                            slug=_clinic_public_slug(clinic), _external=True))
    for area in AREAS:
        if _clinics_near_area(area):
            urls.append(url_for('dashboard.area_page',
                                slug=slugify(area['name']), _external=True))
    items = ''.join(f'<url><loc>{u}</loc></url>' for u in urls)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
           f'{items}</urlset>')
    return current_app.response_class(xml, mimetype='application/xml')


def _clinics_near_area(area, radius_km=5.0):
    """Real listings within radius of an area centre (demo excluded)."""
    from math import asin, cos, radians, sin, sqrt
    out = []
    for listing in _real_clinic_listings():
        dlat = radians(listing['lat'] - area['lat'])
        dlng = radians(listing['lng'] - area['lng'])
        a = (sin(dlat / 2) ** 2 + cos(radians(area['lat']))
             * cos(radians(listing['lat'])) * sin(dlng / 2) ** 2)
        km = 2 * 6371.0 * asin(sqrt(a))
        if km <= radius_km:
            out.append(dict(listing, distance_km=round(km, 1)))
    return sorted(out, key=lambda c: c['distance_km'])


@dashboard_bp.route('/vet-clinics/<slug>')
@limiter.limit('60 per minute')
def area_page(slug):
    """Area SEO page. Indexed only when real clinics exist nearby;
    otherwise noindex with a claim CTA (never index demo/empty pages)."""
    area = next((a for a in AREAS if slugify(a['name']) == slug), None)
    if area is None:
        abort(404)
    clinics = _clinics_near_area(area)
    return render_template('public/area.html', area=area, clinics=clinics)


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


@dashboard_bp.route('/api/map/clinics')
@limiter.limit('60 per minute')
def map_clinics_feed():
    """Read-only clinic feed for the separate 3D Map project pipeline.

    The two projects stay separate (own code, own databases); this feed
    is the contract between them. Public-safe fields only — never owner,
    patient or financial data. A valid X-Internal-Key header (matching
    MAP_PIPELINE_API_KEY) additionally unlocks clinic email and
    updated_at for sync reconciliation. Demo listings are NOT included:
    only real, active clinics with coordinates.
    """
    configured_key = current_app.config.get('MAP_PIPELINE_API_KEY')
    supplied_key = request.headers.get('X-Internal-Key', '')
    internal = bool(
        configured_key and supplied_key
        and hmac.compare_digest(supplied_key, configured_key)
    )
    clinics_by_id = {
        c.id: c for c in Clinic.query.filter(
            Clinic.is_active.is_(True),
            Clinic.deleted_at.is_(None),
            Clinic.latitude.isnot(None),
            Clinic.longitude.isnot(None),
        ).all()
    }
    feed = []
    for listing in _real_clinic_listings():
        clinic = clinics_by_id.get(listing['clinic_id'])
        if clinic is None:
            continue
        entry = {
            'clinic_id': clinic.id,
            'name': listing['name'],
            'slug': listing['slug'],
            'city': listing['city'],
            'address': listing['address'],
            'phone': listing['phone'],
            'latitude': listing['lat'],
            'longitude': listing['lng'],
            'services': listing['services'],
            'hours_label': listing['hours_label'],
            'open_hour': listing['open_hour'],
            'close_hour': listing['close_hour'],
            'bookable': True,
            'species_served': listing.get('species_served', 'both'),
            'emergency_24_7': bool(listing.get('emergency_24_7')),
            'profile_url': url_for(
                'dashboard.clinic_profile', slug=listing['slug'], _external=True),
            'booking_url': url_for(
                'appointments.create', clinic_id=clinic.id, _external=True),
        }
        if internal:
            entry['email'] = clinic.email or ''
            entry['updated_at'] = (
                clinic.updated_at.isoformat() if clinic.updated_at else None)
        feed.append(entry)
    return jsonify({
        'version': 1,
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'count': len(feed),
        'clinics': feed,
    })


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
            'public/clinic_profile.html', clinic=dict(demo, is_demo=True), demo_notice=DEMO_NOTICE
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


# Team groups for the admin Team Status view, in display order.
_TEAM_GROUPS = [
    ('doctors', 'Doctors', ('Doctor',)),
    ('clinical', 'Nurse & Pharmacist', ('Nurse', 'Pharmacist')),
    ('staff', 'Staff & Reception', ('Staff', 'Receptionist')),
    ('admin', 'Admin & Others', ('Admin', 'SuperAdmin')),
]
_LEAVE_EXCEPTION_TYPES = ('full_day_leave', 'partial_day_leave', 'emergency_unavailable')


def _team_status(today, today_appointments):
    """Admin Team Status: every team member of this clinic, active or not.

    Status detail comes only from real data: account is_active, today's
    doctor schedule, approved leave/exceptions covering today, and today's
    appointments. Pet-owner (User role only) accounts are not team members.
    """
    users = (
        tenant_filter(User.query, User)
        .options(db.joinedload(User.staff_profile))
        .filter(User.deleted_at.is_(None))
        .order_by(User.first_name.asc(), User.last_name.asc(), User.username.asc())
        .all()
    )
    if not users:
        return {'members': [], 'groups': [], 'total': 0, 'active': 0, 'inactive': 0}

    roles_by_user = {}
    for user_id, role_name in (
        db.session.query(UserRole.user_id, Role.name)
        .join(Role, UserRole.role_id == Role.id)
        .filter(UserRole.user_id.in_([u.id for u in users]))
        .all()
    ):
        roles_by_user.setdefault(user_id, []).append(role_name)

    # Keep team members only: anyone with a non-owner role, plus role-less
    # clinic accounts (shown under Admin & Others so nobody is hidden).
    team = [
        u for u in users
        if set(roles_by_user.get(u.id, [])) - {'User'} or not roles_by_user.get(u.id)
    ]
    if not team:
        return {'members': [], 'groups': [], 'total': 0, 'active': 0, 'inactive': 0}
    team_ids = [u.id for u in team]

    today_schedules = {}
    scheduled_doctor_ids = set()
    for sched in (
        tenant_filter(DoctorSchedule.query, DoctorSchedule)
        .filter(
            DoctorSchedule.doctor_id.in_(team_ids),
            DoctorSchedule.deleted_at.is_(None),
        )
        .all()
    ):
        scheduled_doctor_ids.add(sched.doctor_id)
        if sched.day_of_week == today.weekday() and sched.is_available:
            today_schedules.setdefault(sched.doctor_id, []).append(sched)

    on_leave_ids = set()
    for leave in (
        tenant_filter(DoctorLeave.query, DoctorLeave)
        .filter(
            DoctorLeave.doctor_id.in_(team_ids),
            DoctorLeave.start_date <= today,
            DoctorLeave.end_date >= today,
            DoctorLeave.deleted_at.is_(None),
        )
        .all()
    ):
        on_leave_ids.add(leave.doctor_id)
    for exc in (
        tenant_filter(DoctorScheduleException.query, DoctorScheduleException)
        .filter(
            DoctorScheduleException.doctor_id.in_(team_ids),
            DoctorScheduleException.exception_type.in_(_LEAVE_EXCEPTION_TYPES),
            DoctorScheduleException.status == 'Approved',
            DoctorScheduleException.start_date <= today,
            DoctorScheduleException.end_date >= today,
            DoctorScheduleException.deleted_at.is_(None),
        )
        .all()
    ):
        on_leave_ids.add(exc.doctor_id)

    appt_stats = {}
    for apt in today_appointments:
        if apt.status in ('Cancelled', 'No-Show'):
            continue
        stats = appt_stats.setdefault(
            apt.doctor_id, {'total': 0, 'waiting': 0, 'in_consult': 0}
        )
        stats['total'] += 1
        if apt.status == 'In-Consultation':
            stats['in_consult'] += 1
        elif apt.status == 'Checked-In' or (
            apt.queue_token and apt.queue_token.status in ('Waiting', 'Issued')
        ):
            stats['waiting'] += 1

    group_of_role = {
        role: key for key, _label, roles in _TEAM_GROUPS for role in roles
    }
    group_rank = {key: i for i, (key, _l, _r) in enumerate(_TEAM_GROUPS)}

    members = []
    for user in team:
        role_names = [r for r in roles_by_user.get(user.id, []) if r != 'User']
        group = next(
            (group_of_role[r] for r in role_names if r in group_of_role), 'admin'
        )
        is_doctor = 'Doctor' in role_names
        raw_name = f"{user.first_name or ''} {user.last_name or ''}".strip() or user.username
        name = doctor_display_name(raw_name) if is_doctor else strip_dr_prefix(raw_name)
        prof = user.staff_profile

        details = []
        if not user.is_active:
            details.append('Account deactivated')
        elif is_doctor:
            if user.id in on_leave_ids:
                details.append('On leave today')
            elif today_schedules.get(user.id):
                times = ' · '.join(
                    f"{_fmt_time(s.start_time)}–{_fmt_time(s.end_time)}"
                    for s in sorted(
                        today_schedules[user.id], key=lambda s: s.start_time
                    )
                )
                details.append(f'Today {times}')
            elif user.id in scheduled_doctor_ids:
                details.append('No schedule today')
            stats = appt_stats.get(user.id)
            if stats:
                if stats['in_consult']:
                    details.append('In consultation now')
                if stats['waiting']:
                    details.append(f"{stats['waiting']} waiting")
                details.append(
                    f"{stats['total']} appointment{'s' if stats['total'] != 1 else ''} today"
                )
        if user.is_active and user.last_login:
            details.append(f"Last login {user.last_login.strftime('%b %d, %I:%M %p')}")

        members.append({
            'user': user,
            'name': name,
            'initials': person_initials(user.first_name, user.last_name, user.username),
            'photo_filename': prof.photo_filename if prof else None,
            'role_label': ', '.join(role_names) if role_names else 'No role assigned',
            'is_doctor': is_doctor,
            'specialization': (prof.specialization or '').strip() if prof else '',
            'detail_url': url_for('dashboard.team_member_detail', user_id=user.id),
            'group': group,
            'is_active': bool(user.is_active),
            'on_leave_today': bool(user.is_active and user.id in on_leave_ids),
            'detail': ' · '.join(details),
            'manage_url': url_for('admin.edit_staff', id=user.id),
            '_rank': group_rank[group],
        })
    members.sort(key=lambda m: (m['_rank'], not m['is_active'], m['name'].lower()))
    for member in members:
        member.pop('_rank', None)

    groups = []
    for key, label, _roles in _TEAM_GROUPS:
        in_group = [m for m in members if m['group'] == key]
        if not in_group:
            continue
        active = sum(1 for m in in_group if m['is_active'])
        groups.append({
            'key': key,
            'label': label,
            'total': len(in_group),
            'active': active,
            'inactive': len(in_group) - active,
        })

    total_active = sum(1 for m in members if m['is_active'])
    return {
        'members': members,
        'groups': groups,
        'total': len(members),
        'active': total_active,
        'inactive': len(members) - total_active,
    }


@dashboard_bp.route('/dashboard/team/<int:user_id>/detail')
@login_required
def team_member_detail(user_id):
    """Admin-only JSON detail for one Team Status card, fetched on click.

    Clinic-scoped: a member of another clinic, a pet-owner account, or a
    deleted user is a 404; non-admin requesters get 403. All values come
    from real records — missing profile/schedule data is reported as
    empty so the UI can show an honest "Not set" state.
    """
    if not (current_user.has_role('Admin') or current_user.has_role('SuperAdmin')):
        return jsonify({'error': 'Admin access required.'}), 403

    user = (
        User.query.options(db.joinedload(User.staff_profile))
        .filter(User.id == user_id, User.deleted_at.is_(None))
        .first()
    )
    tenant_id = get_current_tenant_id()
    if user is None or (tenant_id and user.clinic_id != tenant_id):
        return jsonify({'error': 'Team member not found.'}), 404

    role_names = [
        name for (name,) in (
            db.session.query(Role.name)
            .join(UserRole, UserRole.role_id == Role.id)
            .filter(UserRole.user_id == user.id)
            .all()
        )
        if name != 'User'
    ]
    # Pet-owner-only accounts are not team members.
    if not role_names and user.user_roles.count():
        return jsonify({'error': 'Team member not found.'}), 404

    is_doctor = 'Doctor' in role_names
    raw_name = f"{user.first_name or ''} {user.last_name or ''}".strip() or user.username
    name = doctor_display_name(raw_name) if is_doctor else strip_dr_prefix(raw_name)
    prof = user.staff_profile
    clinic = db.session.get(Clinic, user.clinic_id) if user.clinic_id else None
    fee = prof.consultation_fee if prof else None

    today = date.today()
    schedules = (
        DoctorSchedule.query.filter(
            DoctorSchedule.doctor_id == user.id,
            DoctorSchedule.clinic_id == user.clinic_id,
            DoctorSchedule.deleted_at.is_(None),
        )
        .order_by(DoctorSchedule.day_of_week.asc(), DoctorSchedule.start_time.asc())
        .all()
    )
    available_schedules = [s for s in schedules if s.is_available]
    today_schedules = [
        s for s in available_schedules if s.day_of_week == today.weekday()
    ]

    def _times(rows):
        return ' · '.join(
            f"{_fmt_time(s.start_time)}–{_fmt_time(s.end_time)}"
            for s in rows
        )

    weekly_rows = []
    for day in range(7):
        rows = [s for s in schedules if s.day_of_week == day]
        if not rows:
            continue
        weekly_rows.append({
            'day': ['Monday', 'Tuesday', 'Wednesday', 'Thursday',
                    'Friday', 'Saturday', 'Sunday'][day],
            'is_today': day == today.weekday(),
            'label': _times([s for s in rows if s.is_available]) or 'Not available',
        })

    on_leave_today = bool(
        user.is_active and (
            DoctorLeave.query.filter(
                DoctorLeave.doctor_id == user.id,
                DoctorLeave.clinic_id == user.clinic_id,
                DoctorLeave.start_date <= today,
                DoctorLeave.end_date >= today,
                DoctorLeave.deleted_at.is_(None),
            ).first()
            or DoctorScheduleException.query.filter(
                DoctorScheduleException.doctor_id == user.id,
                DoctorScheduleException.clinic_id == user.clinic_id,
                DoctorScheduleException.exception_type.in_(_LEAVE_EXCEPTION_TYPES),
                DoctorScheduleException.status == 'Approved',
                DoctorScheduleException.start_date <= today,
                DoctorScheduleException.end_date >= today,
                DoctorScheduleException.deleted_at.is_(None),
            ).first()
        )
    )

    appointments_payload = None
    if is_doctor:
        todays = (
            Appointment.query_active()
            .options(
                db.joinedload(Appointment.pet).joinedload(Pet.owner),
                db.joinedload(Appointment.appointment_type),
                db.joinedload(Appointment.queue_token),
            )
            .filter(
                Appointment.doctor_id == user.id,
                Appointment.clinic_id == user.clinic_id,
                Appointment.appointment_date == today,
                Appointment.status.notin_(['Cancelled', 'No-Show']),
            )
            .order_by(Appointment.appointment_time.asc())
            .all()
        )
        waiting = sum(
            1 for a in todays
            if a.status == 'Checked-In' or (
                a.queue_token and a.queue_token.status in ('Waiting', 'Issued')
                and a.status != 'In-Consultation'
            )
        )
        appointments_payload = {
            'booked_today': len(todays),
            'waiting_now': waiting,
            'in_consultation_now': sum(
                1 for a in todays if a.status == 'In-Consultation'
            ),
            'items': [{
                'token': a.queue_token.token_number if a.queue_token else '',
                'time': _fmt_time(a.appointment_time),
                'pet': a.pet.name if a.pet else '',
                'owner': a.pet.owner.full_name if a.pet and a.pet.owner else '',
                'type': a.appointment_type.name if a.appointment_type else '',
                'status': a.status,
            } for a in todays],
        }

    handled_today = None
    if not is_doctor and any(r in role_names for r in ('Staff', 'Receptionist')):
        handled_today = (
            Appointment.query_active()
            .filter(
                Appointment.created_by == user.id,
                Appointment.clinic_id == user.clinic_id,
                Appointment.appointment_date == today,
            )
            .count()
        )

    return jsonify({
        'id': user.id,
        'name': name,
        'initials': person_initials(user.first_name, user.last_name, user.username),
        'photo_url': (
            url_for('static', filename='uploads/staff/' + prof.photo_filename)
            if prof and prof.photo_filename else None
        ),
        'roles': role_names,
        'role_label': ', '.join(role_names) if role_names else 'No role assigned',
        'is_doctor': is_doctor,
        'is_active': bool(user.is_active),
        'status_label': 'Active' if user.is_active else 'Inactive',
        'on_leave_today': on_leave_today,
        'last_login_label': (
            user.last_login.strftime('%b %d, %Y, %I:%M %p')
            if user.last_login else ''
        ),
        'manage_url': url_for('admin.edit_staff', id=user.id),
        'profile': {
            'specialization': (prof.specialization or '').strip() if prof else '',
            'qualification': (prof.qualification or '').strip() if prof else '',
            'experience_years': prof.experience_years if prof else None,
            'department': (prof.department or '').strip() if prof else '',
            'fee_label': (
                f"{(clinic.currency if clinic else None) or 'PKR'} {fee:,.0f}"
                if is_doctor and fee and fee > 0 else ''
            ),
            'bio': (prof.bio or '').strip() if prof else '',
        },
        'schedule': {
            'today_label': _times(today_schedules),
            'weekly_label': _schedule_label(available_schedules),
            'rows': weekly_rows,
        },
        'appointments': appointments_payload,
        'handled_today': handled_today,
    })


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

        # Vaccine/deworming due soon (<=30d) or overdue for my pets.
        horizon = today + timedelta(days=30)
        due_items = []
        if pet_ids:
            for rem in (VaccinationReminder.query
                        .filter(VaccinationReminder.pet_id.in_(pet_ids),
                                VaccinationReminder.status == 'Pending',
                                VaccinationReminder.reminder_date <= horizon)
                        .order_by(VaccinationReminder.reminder_date).all()):
                due_items.append({'pet': rem.pet, 'label': rem.vaccine.name,
                                  'due': rem.reminder_date,
                                  'overdue_days': (today - rem.reminder_date).days})
            for rec in (DewormingRecord.query_active()
                        .filter(DewormingRecord.pet_id.in_(pet_ids),
                                DewormingRecord.next_due_date.isnot(None),
                                DewormingRecord.next_due_date <= horizon)
                        .order_by(DewormingRecord.next_due_date).all()):
                due_items.append({'pet': rec.pet, 'label': 'Deworming',
                                  'due': rec.next_due_date,
                                  'overdue_days': (today - rec.next_due_date).days})
            due_items.sort(key=lambda r: r['due'])

        return render_template(
            'dashboard/user_portal.html',
            due_items=due_items,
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
    # Team Status is admin-only; other roles reaching this template
    # (e.g. Nurse/Pharmacist) do not get the team list.
    team_status = (
        _team_status(today, today_appointments)
        if current_user.has_role('Admin') or current_user.has_role('SuperAdmin')
        else None
    )
    return render_template(
        'dashboard/index.html',
        team_status=team_status,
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

