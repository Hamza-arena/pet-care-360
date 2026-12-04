from datetime import datetime

PLAN_SPECS = {
    'Trial': {'max_pets': 100, 'max_users': 3, 'price_pkr': 0},
    'Starter': {'max_pets': 100, 'max_users': 3, 'price_pkr': 5000},
    'Professional': {'max_pets': 1000, 'max_users': 10, 'price_pkr': 15000},
    'Enterprise': {'max_pets': 100000, 'max_users': 100, 'price_pkr': 35000},
}

PUBLIC_PLAN_SPECS = {
    k: v for k, v in PLAN_SPECS.items() if k != 'Trial'
}

NON_STAFF_ROLE_NAMES = ('User', 'SuperAdmin')


def get_plan_spec(plan_name: str | None) -> dict:
    """Return the plan specification dict for a plan name, defaulting to Trial."""
    if not plan_name:
        return PLAN_SPECS['Trial']
    return PLAN_SPECS.get(plan_name, PLAN_SPECS['Trial'])


def count_active_staff(clinic_id: int | None) -> int:
    """Count active, non-deleted staff users for a clinic (excludes pet-owner 'User' and 'SuperAdmin')."""
    if not clinic_id:
        return 0
    from app.extensions import db
    from app.models.auth import Role, User, UserRole

    return (
        db.session.query(db.func.count(db.distinct(User.id)))
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .filter(
            User.clinic_id == clinic_id,
            User.deleted_at.is_(None),
            User.is_active.is_(True),
            Role.deleted_at.is_(None),
            ~Role.name.in_(NON_STAFF_ROLE_NAMES),
        )
        .scalar()
        or 0
    )


def apply_clinic_plan(
    clinic,
    plan_name: str,
    status: str | None = None,
    ends_at: datetime | None = None,
) -> None:
    """Apply a subscription plan to a clinic and clear any stale quota overrides."""
    if plan_name not in PLAN_SPECS:
        plan_name = 'Professional'
    clinic.subscription_plan = plan_name
    clinic.max_pets = None
    clinic.max_users = None
    if status is not None:
        clinic.subscription_status = status
    if ends_at is not None:
        clinic.subscription_ends_at = ends_at
