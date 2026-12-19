from sqlalchemy.orm import joinedload

WEEKDAY_NAMES = (
    'Monday',
    'Tuesday',
    'Wednesday',
    'Thursday',
    'Friday',
    'Saturday',
    'Sunday',
)

WEEKDAY_CHOICES = [(idx, name) for idx, name in enumerate(WEEKDAY_NAMES)]


def weekday_name(day_of_week) -> str:
    """Return full weekday name for integer 0 (Monday) .. 6 (Sunday)."""
    try:
        idx = int(day_of_week)
    except (TypeError, ValueError):
        return str(day_of_week)
    if 0 <= idx < len(WEEKDAY_NAMES):
        return WEEKDAY_NAMES[idx]
    return f'Day {idx}'


def format_doctor_label(doctor) -> str:
    """Format doctor display label as 'Dr. First Last - Specialization'."""
    from app.utils.display import doctor_display_name
    name = doctor_display_name(
        f"{doctor.first_name or ''} {doctor.last_name or ''}".strip()
    )
    spec = (
        doctor.staff_profile.specialization.strip()
        if doctor.staff_profile and doctor.staff_profile.specialization
        else ''
    )
    return f'{name} - {spec}' if spec else name


def get_doctors(clinic_id=None):
    """Return active, tenant-scoped users with the Doctor role (eager-loaded with staff_profile).

    Admin users are included only when Clinic.allow_admin_as_doctor is explicitly True.
    """
    from app.extensions import db
    from app.models.auth import Role, User, UserRole
    from app.models.clinic import Clinic
    from app.utils.tenant import get_current_tenant_id

    cid = clinic_id if clinic_id is not None else get_current_tenant_id()
    if not cid:
        return []

    clinic = db.session.get(Clinic, cid)
    allowed_roles = ['Doctor']
    if clinic and getattr(clinic, 'allow_admin_as_doctor', False):
        allowed_roles.append('Admin')

    return (
        User.query
        .options(joinedload(User.staff_profile))
        .join(UserRole, User.id == UserRole.user_id)
        .join(Role, UserRole.role_id == Role.id)
        .filter(
            User.clinic_id == cid,
            User.deleted_at.is_(None),
            User.is_active.is_(True),
            Role.name.in_(allowed_roles),
        )
        .distinct()
        .order_by(User.first_name.asc(), User.last_name.asc())
        .all()
    )


def get_doctor_choices(clinic_id=None):
    """Return (id, label) tuples for WTForms SelectField doctor dropdowns."""
    return [(d.id, format_doctor_label(d)) for d in get_doctors(clinic_id)]
