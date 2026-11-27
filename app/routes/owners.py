import re

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.forms.owners import OwnerForm
from app.models import Invoice, Owner, OwnerAddress, log_activity
from app.utils.decorators import staff_required
from app.utils.finance import get_owner_credit_balance, to_decimal
from app.utils.redirects import append_query_param, get_safe_next_url
from app.utils.tenant import assert_tenant_access, get_current_tenant_id, tenant_filter

owners_bp = Blueprint('owners', __name__, url_prefix='/owners')


@owners_bp.route('/')
@login_required
@staff_required
def index():
    page = request.args.get('page', 1, type=int)
    search_q = request.args.get('q', '').strip()

    query = tenant_filter(Owner.query_active(), Owner)
    if search_q:
        search_filter = f"%{search_q}%"
        query = query.filter(
            (Owner.first_name.ilike(search_filter)) |
            (Owner.last_name.ilike(search_filter)) |
            (Owner.phone.ilike(search_filter)) |
            (Owner.email.ilike(search_filter))
        )

    pagination = query.order_by(Owner.created_at.desc()).paginate(page=page, per_page=12, error_out=False)
    return render_template('owners/index.html', pagination=pagination, search_q=search_q)


@owners_bp.route('/new', methods=['GET', 'POST'])
@login_required
@staff_required
def create():
    form = OwnerForm()
    next_url = get_safe_next_url()
    if form.validate_on_submit():
        owner = Owner(
            clinic_id=get_current_tenant_id(),
            first_name=form.first_name.data.strip(),
            last_name=form.last_name.data.strip(),
            email=form.email.data.strip().lower() if form.email.data else None,
            phone=form.phone.data.strip(),
            emergency_contact=form.emergency_contact.data.strip() if form.emergency_contact.data else None,
            date_of_birth=form.date_of_birth.data,
            national_id=form.national_id.data.strip() if form.national_id.data else None,
            notes=form.notes.data,
            registered_by=current_user.id
        )
        db.session.add(owner)
        db.session.flush()

        # Add primary address if provided
        if form.street_address.data or form.city.data:
            address = OwnerAddress(
                owner_id=owner.id,
                street_address=form.street_address.data or 'N/A',
                city=form.city.data or 'N/A',
                state=form.state.data,
                postal_code=form.postal_code.data,
                is_primary=True
            )
            db.session.add(address)

        log_activity('CREATE', 'Owner', owner.id, f'Registered owner {owner.full_name}')
        db.session.commit()
        flash(f'Owner {owner.full_name} registered successfully!', 'success')
        if next_url:
            return redirect(append_query_param(next_url, owner_id=owner.id))
        return redirect(url_for('owners.view', id=owner.id))

    return render_template('owners/form.html', form=form, title='Register New Pet Owner', next_url=next_url)


@owners_bp.route('/<int:id>')
@login_required
def view(id):
    owner = Owner.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(owner)
    if current_user.has_role('User'):
        owner_profile = current_user.owner_profile
        if not owner_profile or owner.id != owner_profile.id:
            abort(403)
    active_pets = [p for p in owner.pets if not p.is_deleted]
    active_invoices = [inv for inv in owner.invoices if not inv.is_deleted]
    outstanding_balance = sum(
        (max(0, to_decimal(inv.balance_due)) for inv in active_invoices if not inv.is_void),
        to_decimal(0),
    )
    credit_balance = get_owner_credit_balance(owner.id)
    return render_template(
        'owners/view.html',
        owner=owner,
        pets=active_pets,
        invoices=active_invoices,
        outstanding_balance=outstanding_balance,
        credit_balance=credit_balance,
    )


@owners_bp.route('/<int:id>/edit', methods=['GET', 'POST'])
@login_required
@staff_required
def edit(id):
    owner = Owner.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(owner)
    form = OwnerForm(obj=owner)
    next_url = get_safe_next_url()

    primary_addr = next((a for a in owner.addresses if a.is_primary and not a.is_deleted), None)

    if request.method == 'GET' and primary_addr:
        form.street_address.data = primary_addr.street_address
        form.city.data = primary_addr.city
        form.state.data = primary_addr.state
        form.postal_code.data = primary_addr.postal_code

    if form.validate_on_submit():
        owner.first_name = form.first_name.data.strip()
        owner.last_name = form.last_name.data.strip()
        owner.email = form.email.data.strip().lower() if form.email.data else None
        owner.phone = form.phone.data.strip()
        owner.emergency_contact = form.emergency_contact.data.strip() if form.emergency_contact.data else None
        owner.date_of_birth = form.date_of_birth.data
        owner.national_id = form.national_id.data.strip() if form.national_id.data else None
        owner.notes = form.notes.data

        if form.street_address.data or form.city.data:
            if primary_addr:
                primary_addr.street_address = form.street_address.data or 'N/A'
                primary_addr.city = form.city.data or 'N/A'
                primary_addr.state = form.state.data
                primary_addr.postal_code = form.postal_code.data
            else:
                new_addr = OwnerAddress(
                    owner_id=owner.id,
                    street_address=form.street_address.data or 'N/A',
                    city=form.city.data or 'N/A',
                    state=form.state.data,
                    postal_code=form.postal_code.data,
                    is_primary=True
                )
                db.session.add(new_addr)

        log_activity('UPDATE', 'Owner', owner.id, f'Updated owner {owner.full_name}')
        db.session.commit()
        flash(f'Owner {owner.full_name} details updated.', 'success')
        if next_url:
            return redirect(append_query_param(next_url, owner_id=owner.id))
        return redirect(url_for('owners.view', id=owner.id))

    return render_template('owners/form.html', form=form, title=f'Edit Owner: {owner.full_name}', owner=owner, next_url=next_url)


@owners_bp.route('/<int:id>/delete', methods=['POST'])
@login_required
@staff_required
def delete(id):
    owner = Owner.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(owner)
    owner.soft_delete(user_id=current_user.id)
    log_activity('DELETE', 'Owner', owner.id, f'Soft-deleted owner {owner.full_name}')
    db.session.commit()

    flash(f'Owner "{owner.full_name}" moved to Recycle Bin. You can restore them anytime from the Admin panel.', 'warning')
    return redirect(url_for('owners.index'))


@owners_bp.route('/api/quick-create', methods=['POST'])
@login_required
@staff_required
def quick_create_api():
    first_name = request.form.get('first_name', '').strip()
    last_name = request.form.get('last_name', '').strip()
    phone = request.form.get('phone', '').strip()
    email = request.form.get('email', '').strip()

    if not first_name or not last_name or not phone:
        return jsonify({'success': False, 'error': 'First name, last name, and phone are required.'}), 400

    owner = Owner(
        clinic_id=get_current_tenant_id(),
        first_name=first_name,
        last_name=last_name,
        email=email.lower() if email else None,
        phone=phone,
        registered_by=current_user.id
    )
    db.session.add(owner)
    db.session.commit()
    log_activity('CREATE', 'Owner', owner.id, f'Quick-registered owner {owner.full_name}')
    return jsonify({
        'success': True,
        'owner': {
            'id': owner.id,
            'name': f"{owner.full_name} ({owner.phone})"
        }
    })


def normalize_phone(phone: str) -> str:
    return re.sub(r'\D', '', phone or '')


def find_duplicate_owners_by_phone(phone: str):
    norm = normalize_phone(phone)
    if not norm:
        return []
    candidates = tenant_filter(Owner.query_active(), Owner).all()
    return [o for o in candidates if normalize_phone(o.phone) == norm]


@owners_bp.route('/check-phone', methods=['GET'])
@login_required
@staff_required
def check_phone():
    raw_phone = (request.args.get('phone') or '').strip()
    matches = find_duplicate_owners_by_phone(raw_phone)
    return jsonify({
        'matches': [
            {
                'id': o.id,
                'text': o.full_name,
                'phone': o.phone,
                'sub': f'{o.phone}' + (f' • {o.email}' if o.email else ''),
            }
            for o in matches
        ]
    })


@owners_bp.route('/quick-create', methods=['POST'])
@login_required
@staff_required
def quick_create_json():
    payload = request.get_json(silent=True) or {}
    form_data = {
        'first_name': (payload.get('first_name') or '').strip(),
        'last_name': (payload.get('last_name') or '').strip(),
        'phone': (payload.get('phone') or '').strip(),
        'email': (payload.get('email') or '').strip(),
    }
    form = OwnerForm(meta={'csrf': False}, data=form_data)
    if not form.validate():
        return jsonify({'ok': False, 'errors': form.errors}), 400

    confirm_dup = bool(payload.get('confirm_duplicate'))
    duplicates = find_duplicate_owners_by_phone(form.phone.data)
    if duplicates and not confirm_dup:
        return jsonify({
            'ok': False,
            'errors': {'phone': ['An owner with this phone number already exists.']},
            'duplicates': [
                {'id': d.id, 'text': d.full_name, 'phone': d.phone}
                for d in duplicates
            ],
        }), 409

    owner = Owner(
        clinic_id=get_current_tenant_id(),
        first_name=form.first_name.data.strip(),
        last_name=form.last_name.data.strip(),
        email=form.email.data.strip().lower() if form.email.data else None,
        phone=form.phone.data.strip(),
        registered_by=current_user.id,
    )
    db.session.add(owner)
    db.session.flush()
    log_activity('CREATE', 'Owner', owner.id, f'Quick-registered owner {owner.full_name}')
    db.session.commit()

    return jsonify({
        'ok': True,
        'owner': {
            'id': owner.id,
            'text': f'{owner.full_name} ({owner.phone})',
            'full_name': owner.full_name,
            'phone': owner.phone,
        },
    }), 201

