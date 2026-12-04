try:
    from datetime import UTC, datetime
except ImportError:
    from datetime import datetime, timezone
    UTC = timezone.utc
import uuid

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.forms.fields import hydrate_lookup_choice, resolve_tenant_record
from app.forms.laboratory import (
    AddLabOrderItemForm,
    LabOrderForm,
    LabResultForm,
    LabTestForm,
    SurgeryForm,
)
from app.models import (
    LabOrder,
    LabOrderItem,
    LabResult,
    LabTest,
    Pet,
    Room,
    Surgery,
    User,
    log_activity,
)
from app.services.charges import cancel_pending_charge, create_charge_from_lab_order_item
from app.utils.decorators import doctor_required, staff_required
from app.utils.finance import to_decimal
from app.utils.staff import get_doctor_choices
from app.utils.tenant import (
    assert_pet_owner_access,
    assert_tenant_access,
    get_current_tenant_id,
    scope_pet_related_query,
    tenant_filter,
)

laboratory_bp = Blueprint('laboratory', __name__, url_prefix='/lab')


def _resolve_or_create_lab_test(form_data):
    """Resolve a selected predefined lab test or create a new custom/manual LabTest."""
    test_mode = getattr(form_data, 'test_mode', None)
    mode_value = test_mode.data if test_mode else 'predefined'
    selected_id = getattr(form_data, 'lab_test_id', None)
    test_id = selected_id.data if selected_id else None
    manual_name = (getattr(form_data, 'manual_name', None) and form_data.manual_name.data or '').strip()

    # If manual mode selected, or test_id is 0/empty, or a manual name was explicitly filled in:
    if mode_value == 'manual' or not test_id or test_id == 0 or (manual_name and not test_id):
        if not manual_name:
            return None, 'Please provide a name for the custom / manual lab test.'

        # Check if an active test with exact same name already exists
        existing = LabTest.query_active().filter(LabTest.name.ilike(manual_name)).first()
        if existing:
            return existing, None

        code = f"LT-{uuid.uuid4().hex[:6].upper()}"
        price_data = getattr(form_data, 'manual_price', None)
        base_price = to_decimal(price_data.data if price_data else 0.0, '0.00')
        cat_data = getattr(form_data, 'manual_category', None)
        category = cat_data.data if cat_data else 'Hematology'
        sample_data = getattr(form_data, 'manual_sample_type', None)
        sample_type = (sample_data.data or '').strip() if sample_data else None
        range_data = getattr(form_data, 'manual_normal_range', None)
        normal_range = (range_data.data or '').strip() if range_data else None
        unit_data = getattr(form_data, 'manual_unit', None)
        unit = (unit_data.data or '').strip() if unit_data else None

        new_test = LabTest(
            name=manual_name,
            code=code,
            category=category,
            sample_type=sample_type or None,
            normal_range=normal_range or None,
            unit=unit or None,
            base_price=base_price,
            turnaround_hours=24
        )
        db.session.add(new_test)
        db.session.flush()
        return new_test, None

    test = db.session.get(LabTest, test_id)
    if not test:
        return None, 'Selected diagnostic test was not found.'
    return test, None


@laboratory_bp.route('/')
@login_required
def index():
    page = request.args.get('page', 1, type=int)
    status_filter = request.args.get('status', '')

    query = tenant_filter(LabOrder.query_active(), LabOrder)
    query = scope_pet_related_query(query, LabOrder.pet_id)
    if status_filter:
        query = query.filter(LabOrder.status == status_filter)

    pagination = query.order_by(LabOrder.order_date.desc()).paginate(page=page, per_page=12, error_out=False)
    return render_template('laboratory/index.html', pagination=pagination, selected_status=status_filter)


@laboratory_bp.route('/orders/new', methods=['GET', 'POST'])
@login_required
@doctor_required
def create_order():
    form = LabOrderForm()
    form.doctor_id.choices = get_doctor_choices()

    pre_pet = request.args.get('pet_id', type=int)
    if pre_pet and request.method == 'GET':
        form.pet_id.data = pre_pet

    hydrate_lookup_choice(form.pet_id, Pet, lambda p: f"{p.name} ({p.species.name})")
    hydrate_lookup_choice(form.lab_test_id, LabTest, lambda t: f"{t.name} ({t.category} - PKR {t.base_price:.2f})")

    if form.validate_on_submit():
        pet = resolve_tenant_record(Pet, form.pet_id.data)
        if not pet:
            flash('Selected pet was not found or access denied.', 'danger')
            return render_template('laboratory/order_form.html', form=form), 403
        target_test, err = _resolve_or_create_lab_test(form)
        if err:
            flash(err, 'danger')
            return render_template('laboratory/order_form.html', form=form)

        order = LabOrder(
            clinic_id=get_current_tenant_id(),
            pet_id=pet.id,
            doctor_id=form.doctor_id.data,
            priority=form.priority.data,
            status='Pending',
            notes=form.notes.data,
            order_date=datetime.now(UTC)
        )
        db.session.add(order)
        db.session.flush()

        # Add initial order item
        item = LabOrderItem(
            lab_order_id=order.id,
            lab_test_id=target_test.id,
            status='Pending'
        )
        db.session.add(item)
        db.session.flush()
        create_charge_from_lab_order_item(item, created_by=current_user.id)
        log_activity('CREATE', 'LabOrder', order.id, f'Placed lab order #{order.id} for Pet ID {order.pet_id} ({target_test.name})')
        db.session.commit()

        flash(f'Lab order #{order.id} placed successfully with {target_test.name}.', 'success')
        return redirect(url_for('laboratory.view_order', id=order.id))

    return render_template('laboratory/order_form.html', form=form)


@laboratory_bp.route('/orders/<int:id>')
@login_required
def view_order(id):
    order = LabOrder.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(order)
    assert_pet_owner_access(order)
    result_form = LabResultForm()
    add_item_form = AddLabOrderItemForm()
    all_tests = LabTest.query_active().order_by(LabTest.category, LabTest.name).all()
    add_item_form.lab_test_id.choices = [(0, '-- Enter Custom / Manual Test Below --')] + [
        (t.id, f"{t.name} ({t.category} - PKR {t.base_price:.2f})") for t in all_tests
    ]
    return render_template(
        'laboratory/view_order.html',
        order=order,
        result_form=result_form,
        add_item_form=add_item_form,
        all_tests=all_tests
    )


@laboratory_bp.route('/orders/<int:id>/items/add', methods=['POST'])
@login_required
@doctor_required
def add_order_item(id):
    order = LabOrder.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(order)
    assert_pet_owner_access(order)

    all_tests = LabTest.query_active().order_by(LabTest.category, LabTest.name).all()
    form = AddLabOrderItemForm()
    form.lab_test_id.choices = [(0, '-- Enter Custom / Manual Test Below --')] + [
        (t.id, f"{t.name} ({t.category} - PKR {t.base_price:.2f})") for t in all_tests
    ]

    if form.validate_on_submit():
        target_test, err = _resolve_or_create_lab_test(form)
        if err:
            flash(err, 'danger')
            return redirect(url_for('laboratory.view_order', id=order.id))

        item = LabOrderItem(
            lab_order_id=order.id,
            lab_test_id=target_test.id,
            status='Pending',
            notes=form.notes.data
        )
        db.session.add(item)
        db.session.flush()
        create_charge_from_lab_order_item(item, created_by=current_user.id)
        if order.status == 'Completed':
            order.status = 'In-Progress'
        log_activity('UPDATE', 'LabOrder', order.id, f'Added test {target_test.name} to Lab Order #{order.id}')
        db.session.commit()
        flash(f'Added test "{target_test.name}" to Lab Order #{order.id}.', 'success')

    return redirect(url_for('laboratory.view_order', id=order.id))


@laboratory_bp.route('/items/<int:item_id>/delete', methods=['POST'])
@login_required
@doctor_required
def delete_order_item(item_id):
    item = LabOrderItem.query.filter_by(id=item_id).first_or_404()
    order = item.lab_order
    assert_tenant_access(order)

    if order.items.count() <= 1:
        flash('An order must retain at least one diagnostic test.', 'warning')
        return redirect(url_for('laboratory.view_order', id=order.id))

    test_name = item.lab_test.name
    cancel_pending_charge('LabOrderItem', item.id, clinic_id=order.clinic_id)
    db.session.delete(item)
    db.session.commit()
    flash(f'Removed test "{test_name}" from Lab Order #{order.id}.', 'info')
    return redirect(url_for('laboratory.view_order', id=order.id))


@laboratory_bp.route('/tests')
@login_required
@staff_required
def test_catalog():
    tests = LabTest.query_active().order_by(LabTest.category, LabTest.name).all()
    form = LabTestForm()
    return render_template('laboratory/tests.html', tests=tests, form=form)


@laboratory_bp.route('/tests/new', methods=['POST'])
@login_required
@staff_required
def create_test():
    form = LabTestForm()
    if form.validate_on_submit():
        code = (form.code.data or '').strip()
        if not code or LabTest.query.filter_by(code=code).first():
            code = f"LT-{uuid.uuid4().hex[:6].upper()}"

        test = LabTest(
            name=form.name.data.strip(),
            code=code,
            category=form.category.data,
            sample_type=(form.sample_type.data or '').strip() or None,
            normal_range=(form.normal_range.data or '').strip() or None,
            unit=(form.unit.data or '').strip() or None,
            base_price=to_decimal(form.base_price.data, '0.00'),
            turnaround_hours=form.turnaround_hours.data or 24,
            description=form.description.data,
        )
        db.session.add(test)
        db.session.commit()
        log_activity('CREATE', 'LabTest', test.id, f'Added lab test {test.name} to catalog')
        flash(f'Diagnostic test "{test.name}" added to catalog.', 'success')
    else:
        for field, errors in form.errors.items():
            for error in errors:
                flash(f"{field}: {error}", 'danger')

    return redirect(url_for('laboratory.test_catalog'))


@laboratory_bp.route('/tests/<int:id>/edit', methods=['POST'])
@login_required
@staff_required
def edit_test(id):
    test = LabTest.query_active().filter_by(id=id).first_or_404()
    form = LabTestForm()
    if form.validate_on_submit():
        test.name = form.name.data.strip()
        if form.code.data and form.code.data.strip():
            existing = LabTest.query.filter(LabTest.code == form.code.data.strip(), LabTest.id != test.id).first()
            if not existing:
                test.code = form.code.data.strip()
        test.category = form.category.data
        test.sample_type = (form.sample_type.data or '').strip() or None
        test.normal_range = (form.normal_range.data or '').strip() or None
        test.unit = (form.unit.data or '').strip() or None
        test.base_price = to_decimal(form.base_price.data, '0.00')
        test.turnaround_hours = form.turnaround_hours.data or 24
        test.description = form.description.data

        db.session.commit()
        log_activity('UPDATE', 'LabTest', test.id, f'Updated lab test {test.name}')
        flash(f'Updated test "{test.name}".', 'success')
    else:
        for field, errors in form.errors.items():
            for error in errors:
                flash(f"{field}: {error}", 'danger')

    return redirect(url_for('laboratory.test_catalog'))


@laboratory_bp.route('/tests/<int:id>/delete', methods=['POST'])
@login_required
@staff_required
def delete_test(id):
    test = LabTest.query_active().filter_by(id=id).first_or_404()
    test.soft_delete(user_id=current_user.id)
    log_activity('DELETE', 'LabTest', test.id, f'Deactivated lab test {test.name}')
    db.session.commit()
    flash(f'Test "{test.name}" removed from catalog.', 'warning')
    return redirect(url_for('laboratory.test_catalog'))


@laboratory_bp.route('/items/<int:item_id>/result', methods=['POST'])
@login_required
@staff_required
def record_result(item_id):
    item = LabOrderItem.query.filter_by(id=item_id).first_or_404()
    form = LabResultForm()
    if form.validate_on_submit():
        result = item.result
        if not result:
            result = LabResult(lab_order_item_id=item.id)
            db.session.add(result)

        result.result_value = form.result_value.data
        result.result_text = form.result_text.data
        result.is_abnormal = form.is_abnormal.data
        result.notes = form.notes.data
        result.performed_by = current_user.id
        result.verified_by = current_user.id
        result.result_date = datetime.now(UTC)

        item.status = 'Completed'
        item.lab_order.status = 'Completed'

        log_activity('UPDATE', 'LabResult', result.id, f'Recorded lab result for Order #{item.lab_order_id}')
        db.session.commit()

        flash('Laboratory test result recorded successfully.', 'success')

    return redirect(url_for('laboratory.view_order', id=item.lab_order_id))


@laboratory_bp.route('/surgeries')
@login_required
def surgeries():
    page = request.args.get('page', 1, type=int)
    pagination = Surgery.query_active().order_by(Surgery.scheduled_date.desc()).paginate(page=page, per_page=12, error_out=False)
    return render_template('laboratory/surgeries.html', pagination=pagination)


@laboratory_bp.route('/surgeries/new', methods=['GET', 'POST'])
@login_required
@doctor_required
def create_surgery():
    form = SurgeryForm()
    form.doctor_id.choices = get_doctor_choices()
    rooms = tenant_filter(Room.query_active(), Room).all()
    form.room_id.choices = [(0, '-- Any Available OR --')] + [(r.id, f"{r.room_number} ({r.room_type or 'Room'})") for r in rooms]

    pre_pet = request.args.get('pet_id', type=int)
    if pre_pet and request.method == 'GET':
        form.pet_id.data = pre_pet

    hydrate_lookup_choice(form.pet_id, Pet, lambda p: f"{p.name} ({p.species.name})")

    if form.validate_on_submit():
        pet = resolve_tenant_record(Pet, form.pet_id.data)
        if not pet:
            flash('Selected pet was not found or access denied.', 'danger')
            return render_template('laboratory/surgery_form.html', form=form), 403
        surgery = Surgery(
            pet_id=pet.id,
            doctor_id=form.doctor_id.data,
            room_id=form.room_id.data if form.room_id.data and form.room_id.data > 0 else None,
            surgery_type=form.surgery_type.data.strip(),
            scheduled_date=form.scheduled_date.data,
            description=form.description.data,
            anesthesia_type=form.anesthesia_type.data,
            status='Scheduled'
        )
        db.session.add(surgery)
        log_activity('CREATE', 'Surgery', surgery.id, f'Scheduled surgery "{surgery.surgery_type}" for Pet ID {surgery.pet_id}')
        db.session.commit()

        flash(f'Surgery "{surgery.surgery_type}" scheduled successfully.', 'success')
        return redirect(url_for('laboratory.surgeries'))

    return render_template('laboratory/surgery_form.html', form=form)

