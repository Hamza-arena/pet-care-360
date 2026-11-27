import csv
import io
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
try:
    from datetime import UTC
except ImportError:
    UTC = timezone.utc
from decimal import Decimal

from flask import (
    Blueprint,
    Response,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from flask_login import current_user, login_required

from app.extensions import db
from app.forms.fields import hydrate_lookup_choice, resolve_tenant_record
from app.forms.finance import InvoiceForm, InvoiceItemForm, PaymentForm
from app.models import (
    Appointment,
    Charge,
    ClinicService,
    Invoice,
    InvoiceItem,
    Medicine,
    MedicineBatch,
    Owner,
    OwnerCredit,
    Payment,
    PaymentMethod,
    Pet,
    StockMovement,
    User,
    log_activity,
)
from app.utils.decorators import admin_required, staff_required
from app.utils.finance import (
    compute_line_total,
    generate_next_invoice_number,
    get_owner_credit_balance,
    recalculate_invoice,
    to_decimal,
)
from app.utils.receipts import generate_invoice_pdf
from app.utils.tenant import assert_tenant_access, get_current_tenant_id, tenant_filter

finance_bp = Blueprint('billing', __name__, url_prefix='/billing')


@finance_bp.route('/')
@login_required
def index():
    page = request.args.get('page', 1, type=int)
    status_filter = request.args.get('status', '')

    active_invoices = tenant_filter(Invoice.query_active(), Invoice)
    if current_user.has_role('User'):
        owner_profile = current_user.owner_profile
        if owner_profile:
            active_invoices = active_invoices.filter(Invoice.owner_id == owner_profile.id)
        else:
            active_invoices = active_invoices.filter(Invoice.id == -1)

    query = active_invoices
    if status_filter:
        query = query.filter(Invoice.status == status_filter)

    pagination = query.order_by(Invoice.issue_date.desc()).paginate(page=page, per_page=12, error_out=False)

    non_void = active_invoices.filter(Invoice.is_void.is_(False))
    total_billed = to_decimal(non_void.with_entities(db.func.sum(Invoice.total_amount)).scalar())
    total_collected = to_decimal(non_void.with_entities(db.func.sum(Invoice.paid_amount)).scalar())
    total_outstanding = max(Decimal('0.00'), total_billed - total_collected)

    return render_template(
        'billing/index.html',
        pagination=pagination,
        selected_status=status_filter,
        total_billed=total_billed,
        total_collected=total_collected,
        total_outstanding=total_outstanding,
    )


@finance_bp.route('/invoices/new', methods=['GET', 'POST'])
@login_required
@staff_required
def create_invoice():
    form = InvoiceForm()

    pre_owner = request.args.get('owner_id', type=int)
    if pre_owner and request.method == 'GET':
        form.owner_id.data = pre_owner

    hydrate_lookup_choice(form.owner_id, Owner, lambda o: f"{o.full_name} ({o.phone})")
    hydrate_lookup_choice(form.pet_id, Pet, lambda p: f"{p.name} ({p.species.name})")

    if form.validate_on_submit():
        owner = resolve_tenant_record(Owner, form.owner_id.data)
        if not owner:
            flash('Selected pet owner was not found or access denied.', 'danger')
            return render_template('billing/invoice_form.html', form=form), 403
        pet = resolve_tenant_record(Pet, form.pet_id.data) if form.pet_id.data else None
        if form.pet_id.data and not pet:
            flash('Selected pet was not found or access denied.', 'danger')
            return render_template('billing/invoice_form.html', form=form), 403

        tenant_id = get_current_tenant_id()
        inv_num = generate_next_invoice_number(tenant_id)

        tax_val = to_decimal(form.tax_amount.data)
        invoice = Invoice(
            clinic_id=tenant_id,
            invoice_number=inv_num,
            owner_id=owner.id,
            pet_id=pet.id if pet else None,
            due_date=form.due_date.data,
            discount_amount=to_decimal(form.discount_amount.data),
            tax_amount=tax_val,
            tax_manual=tax_val > Decimal('0.00'),
            notes=form.notes.data,
            status='Draft',
            created_by=current_user.id
        )
        db.session.add(invoice)
        db.session.flush()

        recalculate_invoice(invoice)
        log_activity('CREATE', 'Invoice', invoice.id, f'Created invoice {invoice.invoice_number} for Owner ID {invoice.owner_id}')
        db.session.commit()

        flash(f'Invoice {invoice.invoice_number} generated. Add items below.', 'success')
        return redirect(url_for('billing.view_invoice', id=invoice.id))

    return render_template('billing/invoice_form.html', form=form)


def _assert_invoice_view_access(invoice):
    assert_tenant_access(invoice)
    if current_user.has_role('User'):
        owner_profile = current_user.owner_profile
        if not owner_profile or invoice.owner_id != owner_profile.id:
            abort(403)


@finance_bp.route('/invoices/<int:id>')
@login_required
def view_invoice(id):
    invoice = Invoice.query_active().filter_by(id=id).first_or_404()
    _assert_invoice_view_access(invoice)
    item_form = InvoiceItemForm()
    payment_form = PaymentForm()

    payment_methods = PaymentMethod.query.filter_by(is_active=True).all()
    payment_form.payment_method_id.choices = [(m.id, m.name) for m in payment_methods]
    payment_form.amount.data = float(max(Decimal('0.00'), invoice.balance_due))

    tenant_id = get_current_tenant_id()
    services = ClinicService.query.filter_by(clinic_id=tenant_id, is_active=True).order_by(ClinicService.category, ClinicService.name).all() if tenant_id else []
    medicines = Medicine.query.filter_by(clinic_id=tenant_id, is_deleted=False).order_by(Medicine.name).all() if tenant_id else []
    currency = invoice.clinic.currency if invoice.clinic and getattr(invoice.clinic, 'currency', None) else 'PKR'

    return render_template(
        'billing/view_invoice.html',
        invoice=invoice,
        item_form=item_form,
        payment_form=payment_form,
        services=services,
        medicines=medicines,
        currency=currency,
    )


@finance_bp.route('/invoices/<int:id>/items/add', methods=['POST'])
@login_required
@staff_required
def add_item(id):
    invoice = Invoice.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(invoice)
    if invoice.is_void or invoice.status != 'Draft':
        abort(400, description='Invoice is issued/voided and locked; items cannot be modified.')

    form = InvoiceItemForm()
    if form.validate_on_submit():
        qty = form.quantity.data
        price = to_decimal(form.unit_price.data)
        disc = to_decimal(form.discount.data)
        total = compute_line_total(qty, price, disc)

        item = InvoiceItem(
            invoice_id=invoice.id,
            description=form.description.data.strip(),
            item_type=form.item_type.data,
            quantity=qty,
            unit_price=price,
            discount=disc,
            total_price=total
        )
        db.session.add(item)

        # Medication stock auto-deduction (FEFO) if item is Pharmacy/Medicine
        if item.item_type in ('Pharmacy', 'Medicine', 'Vaccine'):
            tenant_id = get_current_tenant_id()
            med = Medicine.query.filter(
                Medicine.clinic_id == tenant_id,
                Medicine.deleted_at.is_(None),
                Medicine.name.ilike(f"%{item.description}%")
            ).first()
            if med:
                remaining_to_deduct = qty
                batches = MedicineBatch.query.filter(
                    MedicineBatch.medicine_id == med.id,
                    MedicineBatch.deleted_at.is_(None),
                    MedicineBatch.quantity_remaining > 0
                ).order_by(MedicineBatch.expiry_date.asc()).all()
                for b in batches:
                    if remaining_to_deduct <= 0:
                        break
                    deduct = min(b.quantity_remaining, remaining_to_deduct)
                    b.quantity_remaining -= deduct
                    remaining_to_deduct -= deduct
                    mov = StockMovement(
                        medicine_id=med.id,
                        batch_id=b.id,
                        movement_type='OUT',
                        quantity=deduct,
                        reference_type='Dispense',
                        reference_id=invoice.id,
                        performed_by=current_user.id,
                        notes=f'Invoice #{invoice.invoice_number} ({item.description})'
                    )
                    db.session.add(mov)

        recalculate_invoice(invoice)
        currency = invoice.clinic.currency if invoice.clinic and getattr(invoice.clinic, 'currency', None) else 'PKR'
        log_activity('UPDATE', 'Invoice', invoice.id, f'Added item "{item.description}" ({currency} {total:.2f})')
        db.session.commit()
        flash(f'Added line item: {item.description}', 'success')

    return redirect(url_for('billing.view_invoice', id=invoice.id))


@finance_bp.route('/invoices/<int:id>/services/add', methods=['POST'])
@login_required
@staff_required
def add_service_item(id):
    invoice = Invoice.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(invoice)
    if invoice.is_void or invoice.status != 'Draft':
        abort(400, description='Invoice is issued/voided and locked; items cannot be modified.')

    service_id = request.form.get('service_id', type=int)
    qty = request.form.get('quantity', 1, type=int)
    if not service_id or qty <= 0:
        flash('Invalid service selection or quantity.', 'warning')
        return redirect(url_for('billing.view_invoice', id=invoice.id))

    tenant_id = get_current_tenant_id()
    service = ClinicService.query.filter_by(id=service_id, clinic_id=tenant_id, is_active=True).first_or_404()
    price = to_decimal(service.price)
    disc = to_decimal(request.form.get('discount', 0))
    total = compute_line_total(qty, price, disc)

    item = InvoiceItem(
        invoice_id=invoice.id,
        description=service.name,
        item_type=service.category,
        quantity=qty,
        unit_price=price,
        discount=disc,
        total_price=total
    )
    db.session.add(item)
    recalculate_invoice(invoice)
    currency = invoice.clinic.currency if invoice.clinic and getattr(invoice.clinic, 'currency', None) else 'PKR'
    log_activity('UPDATE', 'Invoice', invoice.id, f'Added service "{service.name}" ({currency} {total:.2f})')
    db.session.commit()
    flash(f'Added service: {service.name}', 'success')
    return redirect(url_for('billing.view_invoice', id=invoice.id))


@finance_bp.route('/invoices/<int:id>/payments/new', methods=['POST'])
@login_required
@staff_required
def add_payment(id):
    invoice = Invoice.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(invoice)
    if invoice.is_void:
        flash('Cannot record payments on a voided invoice.', 'danger')
        return redirect(url_for('billing.view_invoice', id=invoice.id))

    form = PaymentForm()
    payment_methods = PaymentMethod.query.filter_by(is_active=True).all()
    form.payment_method_id.choices = [(m.id, m.name) for m in payment_methods]

    if form.validate_on_submit():
        pay_amount = to_decimal(form.amount.data)
        balance = to_decimal(invoice.balance_due)
        if pay_amount <= Decimal('0.00'):
            flash('Payment amount must be greater than zero.', 'danger')
            return redirect(url_for('billing.view_invoice', id=invoice.id))

        record_credit = request.form.get('record_overpayment_as_credit') == '1'
        if pay_amount > balance and not record_credit:
            flash(f'Payment amount ({pay_amount:.2f}) cannot exceed balance due ({balance:.2f}).', 'danger')
            return redirect(url_for('billing.view_invoice', id=invoice.id))

        applied_to_invoice = min(pay_amount, max(Decimal('0.00'), balance))
        excess_credit = (pay_amount - applied_to_invoice).quantize(Decimal('0.01'))

        payment = None
        if applied_to_invoice > Decimal('0.00'):
            payment = Payment(
                invoice_id=invoice.id,
                payment_method_id=form.payment_method_id.data,
                amount=applied_to_invoice,
                transaction_reference=form.transaction_reference.data,
                notes=form.notes.data,
                status='Completed',
                received_by=current_user.id,
                payment_date=datetime.now(UTC)
            )
            db.session.add(payment)
            db.session.flush()

        if excess_credit > Decimal('0.00'):
            credit = OwnerCredit(
                clinic_id=invoice.clinic_id,
                owner_id=invoice.owner_id,
                invoice_id=invoice.id,
                payment_id=payment.id if payment else None,
                amount=excess_credit,
                reason=f'Overpayment advance from Invoice #{invoice.invoice_number}',
                created_by=current_user.id,
            )
            db.session.add(credit)
            log_activity('CREATE', 'OwnerCredit', None, f'Recorded advance credit of {excess_credit:.2f} for Owner #{invoice.owner_id}')

        recalculate_invoice(invoice)
        currency = invoice.clinic.currency if invoice.clinic and getattr(invoice.clinic, 'currency', None) else 'PKR'

        # Generate / update server-side receipt PDF snapshot
        try:
            pdf_path = generate_invoice_pdf(invoice, layout='a4', force_regenerate=True)
            invoice.receipt_pdf_path = str(pdf_path)
        except Exception:
            pass

        log_activity('CREATE', 'Payment', payment.id if payment else invoice.id, f'Recorded payment of {currency} {pay_amount:.2f} for Invoice #{invoice.invoice_number}')
        db.session.commit()

        flash(f'Payment of {currency} {pay_amount:.2f} recorded successfully!', 'success')

    return redirect(url_for('billing.view_invoice', id=invoice.id))


@finance_bp.route('/invoices/<int:id>/refund', methods=['POST'])
@login_required
@admin_required
def refund_payment(id):
    invoice = Invoice.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(invoice)
    refund_amount = to_decimal(request.form.get('refund_amount', 0))
    reason = (request.form.get('refund_reason') or '').strip()
    if refund_amount <= Decimal('0.00'):
        abort(400, description='Refund amount must be greater than zero.')
    if refund_amount > to_decimal(invoice.paid_amount):
        abort(400, description='Refund amount cannot exceed paid amount.')
    if not reason:
        abort(400, description='Refund reason is required.')

    refund = Payment(
        invoice_id=invoice.id,
        payment_method_id=request.form.get('payment_method_id', type=int),
        amount=-refund_amount,
        transaction_reference=f'REFUND-{invoice.invoice_number}',
        notes=f'Refund: {reason}',
        status='Completed',
        received_by=current_user.id,
        payment_date=datetime.now(UTC),
    )
    db.session.add(refund)
    db.session.flush()
    recalculate_invoice(invoice)
    log_activity('REFUND', 'Payment', refund.id, f'Refunded {refund_amount:.2f} on Invoice #{invoice.invoice_number}. Reason: {reason}')
    db.session.commit()
    flash(f'Refund of {refund_amount:.2f} recorded.', 'warning')
    return redirect(url_for('billing.view_invoice', id=invoice.id))


@finance_bp.route('/invoices/<int:id>/apply-credit', methods=['POST'])
@login_required
@staff_required
def apply_owner_credit(id):
    invoice = Invoice.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(invoice)
    if invoice.is_void:
        abort(400, description='Cannot apply credit to a voided invoice.')

    avail = get_owner_credit_balance(invoice.owner_id)
    bal = max(Decimal('0.00'), to_decimal(invoice.balance_due))
    apply_amt = min(avail, bal)
    if apply_amt <= Decimal('0.00'):
        flash('No available credit or balance due to apply.', 'info')
        return redirect(url_for('billing.view_invoice', id=invoice.id))

    pay = Payment(
        invoice_id=invoice.id,
        amount=apply_amt,
        transaction_reference='OWNER-CREDIT',
        notes='Applied from owner advance credit balance',
        status='Completed',
        received_by=current_user.id,
        payment_date=datetime.now(UTC),
    )
    db.session.add(pay)
    db.session.flush()
    db.session.add(OwnerCredit(
        clinic_id=invoice.clinic_id,
        owner_id=invoice.owner_id,
        invoice_id=invoice.id,
        payment_id=pay.id,
        amount=-apply_amt,
        reason=f'Applied to Invoice #{invoice.invoice_number}',
        created_by=current_user.id,
    ))
    recalculate_invoice(invoice)
    log_activity('UPDATE', 'Invoice', invoice.id, f'Applied owner credit {apply_amt:.2f} to Invoice #{invoice.invoice_number}')
    db.session.commit()
    flash(f'Applied {apply_amt:.2f} from owner credit balance.', 'success')
    return redirect(url_for('billing.view_invoice', id=invoice.id))


@finance_bp.route('/payments/<int:payment_id>/receipt')
@login_required
def payment_receipt(payment_id):
    payment = Payment.query.filter_by(id=payment_id, deleted_at=None).first_or_404()
    invoice = payment.invoice
    _assert_invoice_view_access(invoice)
    currency = invoice.clinic.currency if invoice.clinic and getattr(invoice.clinic, 'currency', None) else 'PKR'
    return render_template('billing/payment_receipt.html', payment=payment, invoice=invoice, currency=currency)


@finance_bp.route('/invoices/<int:id>/pdf')
@login_required
def download_pdf(id):
    invoice = Invoice.query_active().filter_by(id=id).first_or_404()
    _assert_invoice_view_access(invoice)
    fmt = request.args.get('format', 'a4').lower()
    if fmt not in ('a4', 'thermal'):
        fmt = 'a4'
    is_download = request.args.get('download', '0') == '1'

    pdf_path = generate_invoice_pdf(invoice, layout=fmt)
    if not invoice.receipt_pdf_path:
        invoice.receipt_pdf_path = str(pdf_path)
        db.session.commit()

    download_name = f"Receipt-{invoice.invoice_number}-{fmt}.pdf"
    return send_file(
        pdf_path,
        mimetype='application/pdf',
        as_attachment=is_download,
        download_name=download_name
    )


@finance_bp.route('/invoices/<int:id>/issue', methods=['POST'])
@login_required
@staff_required
def issue_invoice(id):
    invoice = Invoice.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(invoice)
    if invoice.is_void or invoice.status != 'Draft':
        abort(400, description='Only Draft invoices can be issued.')
    if invoice.items.count() == 0:
        flash('Cannot issue an empty invoice. Add at least one item.', 'warning')
        return redirect(url_for('billing.view_invoice', id=invoice.id))

    invoice.status = 'Issued'
    invoice.issue_date = datetime.now(UTC)
    recalculate_invoice(invoice)
    log_activity('UPDATE', 'Invoice', invoice.id, f'Issued Invoice #{invoice.invoice_number}')
    db.session.commit()
    flash(f'Invoice #{invoice.invoice_number} has been issued and locked.', 'success')
    return redirect(url_for('billing.view_invoice', id=invoice.id))


@finance_bp.route('/invoices/<int:id>/items/<int:item_id>/delete', methods=['POST'])
@login_required
@staff_required
def delete_item(id, item_id):
    invoice = Invoice.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(invoice)
    if invoice.is_void or invoice.status != 'Draft':
        abort(400, description='Only Draft invoices allow deleting items.')

    item = InvoiceItem.query.filter_by(id=item_id, invoice_id=invoice.id).first_or_404()
    linked_charge = Charge.query.filter_by(invoice_item_id=item.id).first()
    if linked_charge:
        linked_charge.status = 'Pending'
        linked_charge.invoice_item_id = None

    desc = item.description
    db.session.delete(item)
    recalculate_invoice(invoice)
    log_activity('UPDATE', 'Invoice', invoice.id, f'Removed item "{desc}" from Draft Invoice #{invoice.invoice_number}')
    db.session.commit()
    flash(f'Removed item "{desc}".', 'info')
    return redirect(url_for('billing.view_invoice', id=invoice.id))


@finance_bp.route('/invoices/<int:id>/void', methods=['POST'])
@login_required
@admin_required
def void_invoice(id):
    invoice = Invoice.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(invoice)
    if invoice.is_void:
        flash('Invoice is already marked as void.', 'info')
        return redirect(url_for('billing.view_invoice', id=invoice.id))

    has_payments = (
        invoice.payments.filter(Payment.deleted_at.is_(None), Payment.status == 'Completed').count() > 0
        or to_decimal(invoice.paid_amount) > Decimal('0.00')
    )
    if has_payments:
        abort(400, description='Cannot void an invoice with completed payments. Issue a refund or credit note first.')

    reason = (request.form.get('void_reason') or '').strip()
    if not reason:
        abort(400, description='A void reason is required.')

    invoice.is_void = True
    invoice.void_reason = reason
    invoice.voided_at = datetime.now(UTC)
    invoice.voided_by = current_user.id
    invoice.status = 'Void'

    if request.form.get('release_charges') == '1':
        item_ids = [it.id for it in invoice.items.all()]
        if item_ids:
            for ch in Charge.query.filter(Charge.invoice_item_id.in_(item_ids)).all():
                ch.status = 'Pending'
                ch.invoice_item_id = None

    try:
        generate_invoice_pdf(invoice, layout='a4', force_regenerate=True)
    except Exception:
        pass

    log_activity('VOID', 'Invoice', invoice.id, f'Voided invoice #{invoice.invoice_number}. Reason: {reason}')
    db.session.commit()
    flash(f'Invoice #{invoice.invoice_number} has been VOIDED.', 'warning')
    return redirect(url_for('billing.view_invoice', id=invoice.id))


@finance_bp.route('/invoices/<int:id>/credit-note', methods=['POST'])
@login_required
@admin_required
def create_credit_note(id):
    orig = Invoice.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(orig)
    if orig.is_void or orig.invoice_type == 'CreditNote':
        abort(400, description='Cannot create a credit note for a voided invoice or another credit note.')

    amount = to_decimal(request.form.get('credit_amount') or orig.total_amount)
    reason = (request.form.get('credit_reason') or '').strip() or f'Credit note for {orig.invoice_number}'
    if amount <= Decimal('0.00'):
        abort(400, description='Credit note amount must be positive.')

    tenant_id = get_current_tenant_id() or orig.clinic_id
    cn_num = f"CN-{generate_next_invoice_number(tenant_id)}"
    cn = Invoice(
        clinic_id=tenant_id,
        invoice_number=cn_num,
        invoice_type='CreditNote',
        parent_invoice_id=orig.id,
        owner_id=orig.owner_id,
        pet_id=orig.pet_id,
        appointment_id=orig.appointment_id,
        doctor_id=orig.doctor_id,
        status='Issued',
        notes=reason,
        created_by=current_user.id,
    )
    db.session.add(cn)
    db.session.flush()

    db.session.add(InvoiceItem(
        invoice_id=cn.id,
        description=f'Credit adjustment: {reason}'[:200],
        item_type='Adjustment',
        quantity=1,
        unit_price=-amount,
        discount=Decimal('0.00'),
        total_price=-amount,
        reference_type='Invoice',
        reference_id=orig.id,
    ))
    recalculate_invoice(cn)
    log_activity('CREATE', 'Invoice', cn.id, f'Issued Credit Note {cn.invoice_number} (-{amount:.2f}) against {orig.invoice_number}')
    db.session.commit()
    flash(f'Credit Note {cn.invoice_number} issued.', 'success')
    return redirect(url_for('billing.view_invoice', id=cn.id))


@finance_bp.route('/invoices/<int:id>/print')
@login_required
def print_invoice(id):
    invoice = Invoice.query_active().filter_by(id=id).first_or_404()
    _assert_invoice_view_access(invoice)
    return render_template('billing/invoice_print.html', invoice=invoice)


@finance_bp.route('/export/csv')
@login_required
@staff_required
def export_csv():
    query = tenant_filter(Invoice.query_active(), Invoice)
    invoices = query.order_by(Invoice.issue_date.desc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        'Invoice Number',
        'Issue Date',
        'Owner Name',
        'Pet Name',
        'Subtotal',
        'Tax Amount',
        'Discount Amount',
        'Total Amount',
        'Paid Amount',
        'Balance Due',
        'Status',
    ])

    for inv in invoices:
        owner_name = inv.owner.full_name if inv.owner else 'N/A'
        pet_name = inv.pet.name if inv.pet else 'N/A'
        writer.writerow([
            inv.invoice_number,
            inv.issue_date.strftime('%Y-%m-%d %H:%M') if inv.issue_date else '',
            owner_name,
            pet_name,
            f"{inv.subtotal:.2f}",
            f"{inv.tax_amount:.2f}",
            f"{inv.discount_amount:.2f}",
            f"{inv.total_amount:.2f}",
            f"{inv.paid_amount:.2f}",
            f"{inv.balance_due:.2f}",
            inv.status,
        ])

    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename=invoices_report.csv'},
    )


@finance_bp.route('/invoices/<int:id>/delete', methods=['POST'])
@login_required
@staff_required
def delete_invoice(id):
    invoice = Invoice.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(invoice)
    has_completed_payments = (
        invoice.payments.filter(Payment.deleted_at.is_(None), Payment.status == 'Completed').count() > 0
        or to_decimal(invoice.paid_amount) > Decimal('0.00')
    )
    if has_completed_payments:
        flash('Cannot delete an invoice with completed payments. Void or issue a credit note instead.', 'danger')
        return redirect(url_for('billing.view_invoice', id=invoice.id))
    invoice.soft_delete(user_id=current_user.id)
    log_activity('DELETE', 'Invoice', invoice.id, f'Soft-deleted invoice {invoice.invoice_number}')
    db.session.commit()

    flash(f'Invoice {invoice.invoice_number} moved to Recycle Bin.', 'warning')
    return redirect(url_for('billing.index'))


@finance_bp.route('/charges')
@login_required
@staff_required
def list_charges():
    owner_id = request.args.get('owner_id', type=int)
    appointment_id = request.args.get('appointment_id', type=int)
    status = request.args.get('status', 'Pending')

    query = tenant_filter(Charge.query_active(), Charge)
    if owner_id:
        query = query.filter(Charge.owner_id == owner_id)
    if appointment_id:
        query = query.filter(Charge.appointment_id == appointment_id)
    if status and status != 'All':
        query = query.filter(Charge.status == status)

    charges = query.order_by(Charge.created_at.desc()).limit(100).all()
    return render_template(
        'billing/charges.html',
        charges=charges,
        owner_id=owner_id,
        appointment_id=appointment_id,
        selected_status=status,
    )


def _handle_checkout(owner, appointment=None):
    tenant_id = get_current_tenant_id() or owner.clinic_id
    pending_q = tenant_filter(Charge.query_active(), Charge).filter(
        Charge.status == 'Pending',
        Charge.owner_id == owner.id,
    )
    if appointment:
        pending_q = pending_q.filter(
            (Charge.appointment_id == appointment.id) | (Charge.appointment_id.is_(None))
        )
    pending_charges = pending_q.order_by(Charge.created_at.asc()).all()
    payment_methods = tenant_filter(PaymentMethod.query.filter(PaymentMethod.is_active.is_(True)), PaymentMethod).all()
    services = ClinicService.query.filter_by(clinic_id=tenant_id, is_active=True).order_by(ClinicService.category, ClinicService.name).all() if tenant_id else []
    clinic = owner.clinic
    tax_rate = to_decimal(clinic.tax_rate if clinic and clinic.tax_rate is not None else 0)
    currency = clinic.currency if clinic and getattr(clinic, 'currency', None) else 'PKR'

    if request.method == 'POST':
        selected_ids = []
        for raw in request.form.getlist('charge_ids'):
            if str(raw).isdigit():
                selected_ids.append(int(raw))

        extra_desc = (request.form.get('extra_description') or '').strip()
        extra_type = (request.form.get('extra_item_type') or 'Other').strip()
        extra_qty = max(1, request.form.get('extra_quantity', 1, type=int) or 1)
        extra_price = to_decimal(request.form.get('extra_unit_price', 0))
        extra_disc = to_decimal(request.form.get('extra_discount', 0))
        inv_discount = max(Decimal('0.00'), to_decimal(request.form.get('invoice_discount', 0)))

        collect_now = request.form.get('collect_now') == '1'
        pay_amount = to_decimal(request.form.get('payment_amount', 0))
        pay_method_id = request.form.get('payment_method_id', type=int)

        try:
            charges_to_bill = []
            if selected_ids:
                charges_to_bill = (
                    tenant_filter(Charge.query_active(), Charge)
                    .filter(
                        Charge.id.in_(selected_ids),
                        Charge.owner_id == owner.id,
                        Charge.status == 'Pending',
                    )
                    .all()
                )

            if not charges_to_bill and not extra_desc:
                flash('Select at least one pending charge or add a custom item (charges may have already been billed).', 'warning')
                return redirect(request.url)

            inv_num = generate_next_invoice_number(tenant_id)
            invoice = Invoice(
                clinic_id=tenant_id,
                invoice_number=inv_num,
                owner_id=owner.id,
                pet_id=appointment.pet_id if appointment else (charges_to_bill[0].pet_id if charges_to_bill else None),
                appointment_id=appointment.id if appointment else None,
                doctor_id=appointment.doctor_id if appointment else None,
                discount_amount=inv_discount,
                status='Draft',
                created_by=current_user.id,
            )
            db.session.add(invoice)
            db.session.flush()

            for ch in charges_to_bill:
                qty = max(1, request.form.get(f'qty_{ch.id}', ch.quantity, type=int) or ch.quantity)
                line_disc = max(Decimal('0.00'), to_decimal(request.form.get(f'disc_{ch.id}', 0)))
                line_total = compute_line_total(qty, ch.unit_price, line_disc)
                item = InvoiceItem(
                    invoice_id=invoice.id,
                    description=ch.description,
                    item_type=ch.item_type,
                    quantity=qty,
                    unit_price=to_decimal(ch.unit_price),
                    discount=line_disc,
                    total_price=line_total,
                    reference_type=ch.reference_type,
                    reference_id=ch.reference_id,
                )
                db.session.add(item)
                db.session.flush()
                ch.status = 'Billed'
                ch.invoice_item_id = item.id

            if extra_desc:
                extra_total = compute_line_total(extra_qty, extra_price, extra_disc)
                db.session.add(InvoiceItem(
                    invoice_id=invoice.id,
                    description=extra_desc[:200],
                    item_type=extra_type,
                    quantity=extra_qty,
                    unit_price=extra_price,
                    discount=extra_disc,
                    total_price=extra_total,
                ))

            recalculate_invoice(invoice)

            avail_credit = get_owner_credit_balance(owner.id)
            if avail_credit > Decimal('0.00') and to_decimal(invoice.balance_due) > Decimal('0.00'):
                apply_amt = min(avail_credit, to_decimal(invoice.balance_due))
                c_pay = Payment(
                    invoice_id=invoice.id,
                    amount=apply_amt,
                    transaction_reference='OWNER-CREDIT',
                    notes='Auto-applied from owner advance credit',
                    status='Completed',
                    received_by=current_user.id,
                    payment_date=datetime.now(UTC),
                )
                db.session.add(c_pay)
                db.session.flush()
                db.session.add(OwnerCredit(
                    clinic_id=tenant_id,
                    owner_id=owner.id,
                    invoice_id=invoice.id,
                    payment_id=c_pay.id,
                    amount=-apply_amt,
                    reason=f'Auto-applied to Invoice #{invoice.invoice_number}',
                    created_by=current_user.id,
                ))
                recalculate_invoice(invoice)

            if collect_now and pay_amount > Decimal('0.00'):
                if pay_amount > to_decimal(invoice.total_amount):
                    db.session.rollback()
                    flash(f'Payment amount ({pay_amount:.2f}) cannot exceed invoice total ({invoice.total_amount:.2f}).', 'danger')
                    return redirect(request.url)
                if not pay_method_id:
                    db.session.rollback()
                    flash('Please choose a payment method to collect payment.', 'danger')
                    return redirect(request.url)
                payment = Payment(
                    invoice_id=invoice.id,
                    payment_method_id=pay_method_id,
                    amount=pay_amount,
                    status='Completed',
                    received_by=current_user.id,
                    payment_date=datetime.now(UTC),
                )
                db.session.add(payment)
                db.session.flush()
                recalculate_invoice(invoice)

            log_activity('CREATE', 'Invoice', invoice.id, f'Checkout created Invoice #{invoice.invoice_number} for Owner #{owner.id}')
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        flash(f'Invoice {invoice.invoice_number} created successfully!', 'success')
        return redirect(url_for('billing.view_invoice', id=invoice.id))

    return render_template(
        'billing/checkout.html',
        owner=owner,
        appointment=appointment,
        pending_charges=pending_charges,
        payment_methods=payment_methods,
        services=services,
        tax_rate=tax_rate,
        currency=currency,
    )


@finance_bp.route('/checkout/<int:appointment_id>', methods=['GET', 'POST'])
@login_required
@staff_required
def checkout(appointment_id):
    appointment = Appointment.query_active().filter_by(id=appointment_id).first_or_404()
    assert_tenant_access(appointment)
    owner = appointment.pet.owner
    return _handle_checkout(owner, appointment=appointment)


@finance_bp.route('/checkout/owner/<int:owner_id>', methods=['GET', 'POST'])
@login_required
@staff_required
def checkout_owner(owner_id):
    owner = Owner.query_active().filter_by(id=owner_id).first_or_404()
    assert_tenant_access(owner)
    return _handle_checkout(owner, appointment=None)


@finance_bp.route('/reports/daily-closing')
@login_required
@staff_required
def daily_closing_report():
    raw_date = request.args.get('date')
    try:
        target_date = date.fromisoformat(raw_date) if raw_date else date.today()
    except ValueError:
        target_date = date.today()

    payments = (
        tenant_filter(Invoice.query_active(), Invoice)
        .join(Payment, Payment.invoice_id == Invoice.id)
        .filter(
            Payment.deleted_at.is_(None),
            Payment.status == 'Completed',
            db.func.date(Payment.payment_date) == target_date,
        )
        .with_entities(Payment)
        .all()
    )

    by_method = defaultdict(Decimal)
    by_user = defaultdict(Decimal)
    total_collected = Decimal('0.00')
    user_ids = {p.received_by for p in payments if p.received_by}
    users_map = {u.id: f'{u.first_name} {u.last_name}'.strip() or u.username for u in User.query.filter(User.id.in_(user_ids)).all()} if user_ids else {}

    for p in payments:
        amt = to_decimal(p.amount)
        method_name = p.method.name if p.method else (p.transaction_reference or 'Other')
        user_name = users_map.get(p.received_by, 'System')
        by_method[method_name] += amt
        by_user[user_name] += amt
        total_collected += amt

    if request.args.get('export') == 'csv':
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(['Section', 'Name', 'Amount'])
        for k, v in by_method.items():
            w.writerow(['Method', k, f'{v:.2f}'])
        for k, v in by_user.items():
            w.writerow(['Received By', k, f'{v:.2f}'])
        return Response(
            out.getvalue(),
            mimetype='text/csv',
            headers={'Content-Disposition': f'attachment; filename=daily_closing_{target_date.isoformat()}.csv'},
        )

    return render_template(
        'billing/reports.html',
        report_type='daily_closing',
        target_date=target_date,
        by_method=dict(by_method),
        by_user=dict(by_user),
        total_collected=total_collected,
    )


@finance_bp.route('/reports/aging')
@login_required
@staff_required
def aging_report():
    today = date.today()
    invoices = (
        tenant_filter(Invoice.query_active(), Invoice)
        .filter(Invoice.is_void.is_(False), Invoice.status != 'Paid')
        .all()
    )
    buckets = {}
    for inv in invoices:
        bal = max(Decimal('0.00'), to_decimal(inv.balance_due))
        if bal <= Decimal('0.00'):
            continue
        ref_date = inv.due_date or (inv.issue_date.date() if inv.issue_date else today)
        days = (today - ref_date).days
        row = buckets.setdefault(inv.owner_id, {
            'owner': inv.owner,
            'b0_30': Decimal('0.00'),
            'b31_60': Decimal('0.00'),
            'b61_plus': Decimal('0.00'),
            'total': Decimal('0.00'),
        })
        if days <= 30:
            row['b0_30'] += bal
        elif days <= 60:
            row['b31_60'] += bal
        else:
            row['b61_plus'] += bal
        row['total'] += bal

    rows = sorted(buckets.values(), key=lambda r: r['total'], reverse=True)
    if request.args.get('export') == 'csv':
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(['Owner', '0-30 Days', '31-60 Days', '61+ Days', 'Total Outstanding'])
        for r in rows:
            w.writerow([r['owner'].full_name if r['owner'] else 'N/A', f"{r['b0_30']:.2f}", f"{r['b31_60']:.2f}", f"{r['b61_plus']:.2f}", f"{r['total']:.2f}"])
        return Response(
            out.getvalue(),
            mimetype='text/csv',
            headers={'Content-Disposition': 'attachment; filename=aging_report.csv'},
        )

    return render_template('billing/reports.html', report_type='aging', aging_rows=rows)


@finance_bp.route('/reports/revenue')
@login_required
@staff_required
def revenue_report():
    today = date.today()
    raw_start = request.args.get('start')
    raw_end = request.args.get('end')
    try:
        start_date = date.fromisoformat(raw_start) if raw_start else today.replace(day=1)
    except ValueError:
        start_date = today.replace(day=1)
    try:
        end_date = date.fromisoformat(raw_end) if raw_end else today
    except ValueError:
        end_date = today

    invoices = (
        tenant_filter(Invoice.query_active(), Invoice)
        .filter(
            Invoice.is_void.is_(False),
            db.func.date(Invoice.issue_date) >= start_date,
            db.func.date(Invoice.issue_date) <= end_date,
        )
        .all()
    )

    by_category = defaultdict(Decimal)
    by_doctor = defaultdict(Decimal)
    doc_ids = {inv.doctor_id for inv in invoices if inv.doctor_id}
    docs_map = {u.id: f'Dr. {u.first_name} {u.last_name}'.strip() for u in User.query.filter(User.id.in_(doc_ids)).all()} if doc_ids else {}

    for inv in invoices:
        doc_name = docs_map.get(inv.doctor_id, 'Unassigned')
        by_doctor[doc_name] += to_decimal(inv.total_amount)
        for item in inv.items.all():
            by_category[item.item_type or 'Other'] += to_decimal(item.total_price)

    if request.args.get('export') == 'csv':
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(['Dimension', 'Name', 'Amount'])
        for k, v in by_category.items():
            w.writerow(['Category', k, f'{v:.2f}'])
        for k, v in by_doctor.items():
            w.writerow(['Doctor', k, f'{v:.2f}'])
        return Response(
            out.getvalue(),
            mimetype='text/csv',
            headers={'Content-Disposition': f'attachment; filename=revenue_{start_date}_{end_date}.csv'},
        )

    return render_template(
        'billing/reports.html',
        report_type='revenue',
        start_date=start_date,
        end_date=end_date,
        by_category=dict(by_category),
        by_doctor=dict(by_doctor),
    )

