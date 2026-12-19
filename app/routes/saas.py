import json
import os
import re
try:
    from datetime import UTC, datetime, timedelta
except ImportError:
    from datetime import datetime, timedelta, timezone
    UTC = timezone.utc

from flask import (
    Blueprint,
    Response,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required, login_user

from app.extensions import db, limiter
from app.forms.public import ClaimClinicForm
from app.models.audit import log_activity
from app.models.auth import Role, User, UserRole
from app.models.clinic import Clinic
from app.models.finance import Invoice
from app.models.lookups import DEFAULT_PHARMACY_CATEGORIES, LookupOption
from app.models.owners import Owner
from app.models.pets import Pet
from app.models.pharmacy import Medicine
from app.utils.decorators import admin_required
from app.utils.tenant import get_current_clinic, get_current_tenant_id, tenant_filter

from app.utils.plans import PLAN_SPECS, PUBLIC_PLAN_SPECS, apply_clinic_plan, count_active_staff

saas_bp = Blueprint('saas', __name__)


def _whatsapp_demo_url():
    """WhatsApp demo link from configured clinic phone; never invent a number."""
    clinic = get_current_clinic()
    phone = os.environ.get("PETCARE360_WHATSAPP_NUMBER") or (
        getattr(clinic, "phone", None) if clinic else None
    )
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 10:
        return None
    text = "Assalam-o-Alaikum, I run a vet clinic and want a 15-minute PetCare360 demo."
    from urllib.parse import quote
    return f"https://wa.me/{digits}?text={quote(text)}"


@saas_bp.route('/for-clinics')
def for_clinics():
    return render_template(
        'saas/for_clinics.html',
        plans=PUBLIC_PLAN_SPECS,
        whatsapp_demo_url=_whatsapp_demo_url(),
    )


@saas_bp.route('/sample-tour')
def sample_tour():
    """No-signup sample-clinic tour for clinic buyers (labelled demo)."""
    return render_template(
        'saas/sample_tour.html',
        whatsapp_demo_url=_whatsapp_demo_url(),
    )


@saas_bp.route('/claim-clinic', methods=['GET', 'POST'])
@limiter.limit('10 per minute')
def claim_clinic():
    """Claim-your-clinic flow: owner submits details, we verify manually
    on WhatsApp before any listing goes live (no fake/unverified pins)."""
    form = ClaimClinicForm()
    if form.validate_on_submit():
        detail = (
            f"Claim request: {form.clinic_name.data.strip()} "
            f"({form.city.data.strip()}) by {form.owner_name.data.strip()} "
            f"WhatsApp {form.whatsapp.data.strip()} "
            f"category={form.species_served.data} "
            f"emergency_24_7={bool(form.emergency_24_7.data)}"
            + (f" — {form.message.data.strip()[:300]}" if form.message.data else "")
        )
        log_activity('CLAIM_REQUEST', 'Clinic', None, detail)
        db.session.commit()
        flash(
            'Shukriya! Aapki claim request mil gayi hai. Hum WhatsApp par '
            'verify karke aapki clinic map par live karenge.',
            'success',
        )
        return redirect(url_for('saas.claim_clinic'))
    return render_template(
        'saas/claim_clinic.html', form=form,
        whatsapp_demo_url=_whatsapp_demo_url(),
    )


@saas_bp.route('/pricing')
def pricing():
    return render_template(
        'saas/pricing.html',
        plans=PUBLIC_PLAN_SPECS,
        whatsapp_demo_url=_whatsapp_demo_url(),
    )


@saas_bp.route('/terms')
def terms():
    return render_template('saas/terms.html')


@saas_bp.route('/privacy')
def privacy():
    return render_template('saas/privacy.html')


@saas_bp.route('/register-clinic', methods=['GET', 'POST'])
def register_clinic():
    """Self-service clinic signup wizard with 14-day trial initialization."""
    if request.method == 'POST':
        clinic_name = request.form.get('clinic_name', '').strip()
        city = request.form.get('city', '').strip()
        phone = request.form.get('phone', '').strip()
        clinic_email = request.form.get('clinic_email', '').strip().lower()

        username = request.form.get('admin_username', '').strip()
        email = request.form.get('admin_email', '').strip().lower()
        password = request.form.get('admin_password', '').strip()

        if not clinic_name or not username or not email or not password:
            flash('Please complete all required fields.', 'danger')
            return render_template('saas/register.html', plans=PLAN_SPECS)

        if User.query.filter((User.email == email) | (User.username == username)).first():
            flash('A user with that email or username already exists.', 'warning')
            return render_template('saas/register.html', plans=PLAN_SPECS)

        # Initialize new Clinic with 14-day trial
        now = datetime.now(UTC)
        clinic = Clinic(
            name=clinic_name,
            city=city or 'Central',
            phone=phone or 'N/A',
            email=clinic_email or email,
            is_active=True,
            subscription_plan='Trial',
            subscription_status='trialing',
            trial_ends_at=now + timedelta(days=14),
            max_pets=None,
            max_users=None,
        )
        db.session.add(clinic)
        db.session.flush()

        # Start each new clinic with editable pharmacy categories.
        db.session.add_all([
            LookupOption(
                clinic_id=clinic.id,
                kind='pharmacy_category',
                name=name,
            )
            for name in DEFAULT_PHARMACY_CATEGORIES
        ])

        # Ensure Admin role exists
        admin_role = Role.query.filter_by(name='Admin').first()
        if not admin_role:
            admin_role = Role(name='Admin', description='Administrator')
            db.session.add(admin_role)
            db.session.flush()

        # Create clinic admin user
        user = User(
            clinic_id=clinic.id,
            email=email,
            username=username,
            first_name='Clinic',
            last_name='Admin',
            is_active=True,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.flush()

        ur = UserRole(user_id=user.id, role_id=admin_role.id)
        db.session.add(ur)
        db.session.commit()

        login_user(user)
        flash(f'Welcome to PetCare 360! Your 14-day trial for {clinic.name} has begun.', 'success')
        return redirect(url_for('dashboard.index'))

    return render_template('saas/register.html', plans=PLAN_SPECS)


@saas_bp.route('/subscription/status')
@login_required
def subscription_status():
    """Overview of clinic subscription tier, expiration date, and quota utilization."""
    clinic = get_current_clinic()
    if not clinic:
        flash('No clinic associated with your account.', 'danger')
        return redirect(url_for('dashboard.index'))

    tenant_id = get_current_tenant_id()
    pet_count = tenant_filter(Pet.query_active(), Pet).count()
    user_count = count_active_staff(tenant_id)

    days_left = 0
    if clinic.subscription_status == 'trialing' and clinic.trial_ends_at:
        now = datetime.now(UTC)
        end = clinic.trial_ends_at if clinic.trial_ends_at.tzinfo else clinic.trial_ends_at.replace(tzinfo=UTC)
        days_left = max(0, (end - now).days)

    return render_template(
        'saas/subscription_status.html',
        clinic=clinic,
        pet_count=pet_count,
        user_count=user_count,
        days_left=days_left,
        plans=PLAN_SPECS,
    )


@saas_bp.route('/subscription/activate', methods=['POST'])
@login_required
@admin_required
def activate_subscription():
    """Upgrade or renew subscription plan."""
    clinic = get_current_clinic()
    plan_name = request.form.get('plan_name', 'Professional')

    apply_clinic_plan(
        clinic,
        plan_name,
        status='active',
        ends_at=datetime.now(UTC) + timedelta(days=365),
    )

    db.session.commit()
    flash(f'Successfully upgraded to {clinic.subscription_plan} plan! Your subscription is active for 1 year.', 'success')
    return redirect(url_for('saas.subscription_status'))


@saas_bp.route('/subscription/export-data')
@login_required
@admin_required
def export_clinic_data():
    """Allow clinic to download their entire tenant-scoped data in JSON format."""
    clinic = get_current_clinic()
    tenant_id = get_current_tenant_id()

    owners = tenant_filter(Owner.query_active(), Owner).all()
    pets = tenant_filter(Pet.query_active(), Pet).all()
    invoices = tenant_filter(Invoice.query_active(), Invoice).all()
    medicines = tenant_filter(Medicine.query_active(), Medicine).all()

    payload = {
        'clinic': {
            'id': clinic.id,
            'name': clinic.name,
            'email': clinic.email,
            'exported_at': datetime.now(UTC).isoformat(),
        },
        'owners': [
            {'id': o.id, 'name': f"{o.first_name} {o.last_name}", 'email': o.email, 'phone': o.phone}
            for o in owners
        ],
        'pets': [
            {'id': p.id, 'name': p.name, 'owner_id': p.owner_id, 'species': p.species.name if p.species else 'N/A'}
            for p in pets
        ],
        'invoices': [
            {'id': i.id, 'invoice_number': i.invoice_number, 'total': float(i.total_amount), 'status': i.status}
            for i in invoices
        ],
        'pharmacy_medicines': [
            {'id': m.id, 'name': m.name, 'unit': m.unit, 'minimum_stock': m.minimum_stock}
            for m in medicines
        ],
    }

    response = Response(
        json.dumps(payload, indent=2),
        mimetype='application/json',
        headers={'Content-Disposition': f'attachment;filename=petcare360_export_clinic_{tenant_id}.json'}
    )
    return response


@saas_bp.route('/superadmin/clinics')
@login_required
def superadmin_clinics():
    """Global Super-Admin control view for managing tenant states."""
    if not current_user.has_role('SuperAdmin'):
        return render_template('errors/403.html'), 403

    clinics = Clinic.query.order_by(Clinic.created_at.desc()).all()
    return render_template('saas/superadmin_clinics.html', clinics=clinics, plans=PLAN_SPECS)


@saas_bp.route('/superadmin/clinics/<int:id>/change-plan', methods=['POST'])
@login_required
def superadmin_change_plan(id):
    """Super-Admin action to change a clinic's subscription plan and reset overrides."""
    if not current_user.has_role('SuperAdmin'):
        return render_template('errors/403.html'), 403

    clinic = db.session.get(Clinic, id)
    if not clinic:
        return jsonify({'error': 'Clinic not found'}), 404

    plan_name = request.form.get('plan_name', '').strip()
    if plan_name not in PLAN_SPECS:
        flash('Invalid plan selected.', 'danger')
        return redirect(url_for('saas.superadmin_clinics'))

    apply_clinic_plan(clinic, plan_name)
    db.session.commit()
    flash(f"Clinic '{clinic.name}' plan updated to {clinic.subscription_plan}.", 'success')
    return redirect(url_for('saas.superadmin_clinics'))


@saas_bp.route('/superadmin/clinics/<int:id>/toggle-status', methods=['POST'])
@login_required
def superadmin_toggle_status(id):
    """Super-Admin action to suspend or activate any clinic."""
    if not current_user.has_role('SuperAdmin'):
        return render_template('errors/403.html'), 403

    clinic = db.session.get(Clinic, id)
    if not clinic:
        return jsonify({'error': 'Clinic not found'}), 404

    action = request.form.get('action')
    if action == 'suspend':
        clinic.subscription_status = 'suspended'
        clinic.is_active = False
    elif action == 'activate':
        clinic.subscription_status = 'active'
        clinic.is_active = True
        clinic.subscription_ends_at = datetime.now(UTC) + timedelta(days=365)

    db.session.commit()
    flash(f"Clinic '{clinic.name}' status updated to {clinic.subscription_status}.", 'info')
    return redirect(url_for('saas.superadmin_clinics'))


@saas_bp.route('/admin/claim-requests')
@login_required
@admin_required
def claim_requests_inbox():
    """Admin inbox for claim-your-clinic leads (from audit log).

    Each lead can be marked handled; handling is itself audit-logged
    (CLAIM_HANDLED with entity_id = claim audit id) so nothing is lost.
    Verification still happens manually on WhatsApp before listing.
    """
    from app.models.audit import AuditLog

    claims = (AuditLog.query.filter_by(action='CLAIM_REQUEST')
              .order_by(AuditLog.created_at.desc()).limit(100).all())
    handled_ids = {
        row.entity_id for row in
        AuditLog.query.filter_by(action='CLAIM_HANDLED').all()
    }
    rows = [{'claim': c, 'handled': c.id in handled_ids} for c in claims]
    pending = sum(1 for r in rows if not r['handled'])
    return render_template('saas/claim_requests_inbox.html',
                           rows=rows, pending=pending)


@saas_bp.route('/admin/claim-requests/<int:claim_id>/handled', methods=['POST'])
@login_required
@admin_required
def claim_request_handled(claim_id):
    from app.models.audit import AuditLog

    claim = AuditLog.query.filter_by(id=claim_id,
                                     action='CLAIM_REQUEST').first()
    if claim is None:
        flash('Claim request not found.', 'danger')
        return redirect(url_for('saas.claim_requests_inbox'))
    log_activity('CLAIM_HANDLED', 'Clinic', claim.id,
                 f'Claim lead handled: {(claim.details or "")[:200]}')
    db.session.commit()
    flash('Claim lead marked as handled.', 'success')
    return redirect(url_for('saas.claim_requests_inbox'))
