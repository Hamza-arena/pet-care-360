import csv
import io
try:
    from datetime import UTC, date, datetime, timedelta
except ImportError:
    from datetime import date, datetime, timedelta, timezone
    UTC = timezone.utc
from decimal import Decimal
from pathlib import Path

from flask import (
    Blueprint,
    Response,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import func

from app.extensions import db
from app.models import (
    Appointment,
    Clinic,
    ClinicService,
    Invoice,
    InvoiceItem,
    Medicine,
    MedicineBatch,
    Owner,
    Payment,
    PaymentMethod,
    Pet,
    Role,
    StaffProfile,
    User,
    UserRole,
    VaccinationRecord,
)
from app.utils.decorators import staff_required
from app.utils.tenant import assert_tenant_access, get_current_tenant_id, tenant_filter

reports_bp = Blueprint('reports', __name__, url_prefix='/reports')


def _parse_date_range():
    today = date.today()
    default_start = today.replace(day=1)  # first day of this month
    default_end = today

    start_str = request.args.get('start_date')
    end_str = request.args.get('end_date')

    try:
        start_date = datetime.strptime(start_str, '%Y-%m-%d').date() if start_str else default_start
    except (ValueError, TypeError):
        start_date = default_start

    try:
        end_date = datetime.strptime(end_str, '%Y-%m-%d').date() if end_str else default_end
    except (ValueError, TypeError):
        end_date = default_end

    return start_date, end_date


@reports_bp.route('/')
@login_required
@staff_required
def index():
    start_date, end_date = _parse_date_range()
    tenant_id = get_current_tenant_id()
    clinic = Clinic.query.get(tenant_id) if tenant_id else None
    currency = clinic.currency if clinic and getattr(clinic, 'currency', None) else 'PKR'

    # Datetime range boundaries for timestamp filtering
    dt_start = datetime.combine(start_date, datetime.min.time())
    dt_end = datetime.combine(end_date, datetime.max.time())

    # 1. Overview Financial Totals
    payments_query = (
        db.session.query(func.coalesce(func.sum(Payment.amount), Decimal('0.00')))
        .join(Invoice, Payment.invoice_id == Invoice.id)
        .filter(Payment.deleted_at.is_(None))
        .filter(Invoice.clinic_id == tenant_id)
        .filter(Payment.payment_date >= dt_start, Payment.payment_date <= dt_end)
    )
    period_revenue = payments_query.scalar() or Decimal('0.00')

    invoices_query = (
        db.session.query(func.coalesce(func.sum(Invoice.total_amount), Decimal('0.00')))
        .filter(Invoice.deleted_at.is_(None))
        .filter(Invoice.is_void == False)
        .filter(Invoice.clinic_id == tenant_id)
        .filter(Invoice.issue_date >= dt_start, Invoice.issue_date <= dt_end)
    )
    period_invoiced = invoices_query.scalar() or Decimal('0.00')

    outstanding_query = (
        db.session.query(func.coalesce(func.sum(Invoice.total_amount - Invoice.paid_amount), Decimal('0.00')))
        .filter(Invoice.deleted_at.is_(None))
        .filter(Invoice.is_void == False)
        .filter(Invoice.clinic_id == tenant_id)
        .filter(Invoice.status.in_(['Unpaid', 'Partially-Paid']))
    )
    total_outstanding = outstanding_query.scalar() or Decimal('0.00')

    consultations_count = (
        tenant_filter(Appointment.query_active(), Appointment)
        .filter(Appointment.appointment_date >= start_date, Appointment.appointment_date <= end_date)
        .count()
    )

    # 2. Daily Revenue Breakdown in period
    daily_revenue_rows = (
        db.session.query(
            func.date(Payment.payment_date).label('pay_date'),
            func.coalesce(func.sum(Payment.amount), Decimal('0.00')).label('total_collected'),
            func.count(Payment.id).label('payment_count'),
        )
        .join(Invoice, Payment.invoice_id == Invoice.id)
        .filter(Payment.deleted_at.is_(None))
        .filter(Invoice.clinic_id == tenant_id)
        .filter(Payment.payment_date >= dt_start, Payment.payment_date <= dt_end)
        .group_by(func.date(Payment.payment_date))
        .order_by(func.date(Payment.payment_date).desc())
        .all()
    )

    # 3. Revenue & Consultations per Veterinarian (Doctor)
    doctor_role = Role.query.filter(Role.name.ilike('Doctor')).first()
    if doctor_role:
        vets = (
            User.query_active().filter_by(clinic_id=tenant_id, is_active=True)
            .join(UserRole, User.id == UserRole.user_id)
            .filter(UserRole.role_id == doctor_role.id)
            .all()
        )
    else:
        vets = []

    vet_reports = []
    for vet in vets:
        vet_apps = (
            tenant_filter(Appointment.query_active(), Appointment)
            .filter(Appointment.doctor_id == vet.id)
            .filter(Appointment.appointment_date >= start_date, Appointment.appointment_date <= end_date)
            .count()
        )
        vet_billed = (
            db.session.query(func.coalesce(func.sum(Invoice.total_amount), Decimal('0.00')))
            .filter(Invoice.doctor_id == vet.id, Invoice.clinic_id == tenant_id, Invoice.deleted_at.is_(None), Invoice.is_void == False)
            .filter(Invoice.issue_date >= dt_start, Invoice.issue_date <= dt_end)
            .scalar() or Decimal('0.00')
        )
        vet_reports.append({
            'vet': vet,
            'appointments_count': vet_apps,
            'total_billed': vet_billed,
        })
    vet_reports.sort(key=lambda x: x['total_billed'], reverse=True)

    # 4. Top Services and Billed Procedures
    top_services = (
        db.session.query(
            InvoiceItem.description,
            InvoiceItem.item_type,
            func.sum(InvoiceItem.quantity).label('total_qty'),
            func.sum(InvoiceItem.total_price).label('total_revenue'),
        )
        .join(Invoice, InvoiceItem.invoice_id == Invoice.id)
        .filter(Invoice.clinic_id == tenant_id, Invoice.deleted_at.is_(None), Invoice.is_void == False)
        .filter(Invoice.issue_date >= dt_start, Invoice.issue_date <= dt_end)
        .group_by(InvoiceItem.description, InvoiceItem.item_type)
        .order_by(func.sum(InvoiceItem.total_price).desc())
        .limit(10)
        .all()
    )

    # 5. Outstanding Accounts Receivable
    outstanding_invoices = (
        tenant_filter(Invoice.query_active(), Invoice)
        .options(db.joinedload(Invoice.owner), db.joinedload(Invoice.pet))
        .filter(Invoice.status.in_(['Unpaid', 'Partially-Paid']), Invoice.is_void == False)
        .order_by(Invoice.issue_date.asc())
        .limit(20)
        .all()
    )

    # 6. Pharmacy & Stock Valuation
    batches_subq = (
        db.session.query(
            MedicineBatch.medicine_id,
            func.coalesce(func.sum(MedicineBatch.quantity_remaining), 0).label('total_qty'),
        )
        .filter(MedicineBatch.deleted_at.is_(None))
        .group_by(MedicineBatch.medicine_id)
        .subquery()
    )

    medicines = (
        tenant_filter(Medicine.query_active(), Medicine)
        .outerjoin(batches_subq, Medicine.id == batches_subq.c.medicine_id)
        .add_columns(func.coalesce(batches_subq.c.total_qty, 0).label('stock_qty'))
        .order_by(Medicine.name.asc())
        .all()
    )

    stock_items = []
    total_inventory_value = Decimal('0.00')
    for med, qty in medicines:
        val = (Decimal(qty) * Decimal(str(med.base_price or 0.00))).quantize(Decimal('0.01'))
        total_inventory_value += val
        stock_items.append({
            'medicine': med,
            'qty': int(qty),
            'value': val,
            'is_low': int(qty) <= (med.minimum_stock or 0),
        })

    return render_template(
        'reports/index.html',
        start_date=start_date,
        end_date=end_date,
        period_revenue=period_revenue,
        period_invoiced=period_invoiced,
        total_outstanding=total_outstanding,
        consultations_count=consultations_count,
        daily_revenue_rows=daily_revenue_rows,
        vet_reports=vet_reports,
        top_services=top_services,
        outstanding_invoices=outstanding_invoices,
        stock_items=stock_items,
        total_inventory_value=total_inventory_value,
        currency=currency,
    )


@reports_bp.route('/export/revenue/csv')
@login_required
@staff_required
def export_revenue_csv():
    start_date, end_date = _parse_date_range()
    tenant_id = get_current_tenant_id()
    dt_start = datetime.combine(start_date, datetime.min.time())
    dt_end = datetime.combine(end_date, datetime.max.time())

    rows = (
        db.session.query(
            func.date(Payment.payment_date).label('pay_date'),
            func.coalesce(func.sum(Payment.amount), Decimal('0.00')).label('total_collected'),
            func.count(Payment.id).label('payment_count'),
        )
        .join(Invoice, Payment.invoice_id == Invoice.id)
        .filter(Payment.deleted_at.is_(None))
        .filter(Invoice.clinic_id == tenant_id)
        .filter(Payment.payment_date >= dt_start, Payment.payment_date <= dt_end)
        .group_by(func.date(Payment.payment_date))
        .order_by(func.date(Payment.payment_date).desc())
        .all()
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Date', 'Total Collections', 'Transactions Count'])
    for r in rows:
        writer.writerow([r.pay_date, f"{r.total_collected:.2f}", r.payment_count])

    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': f'attachment; filename=revenue_{start_date}_{end_date}.csv'},
    )


@reports_bp.route('/export/vets/csv')
@login_required
@staff_required
def export_vets_csv():
    start_date, end_date = _parse_date_range()
    tenant_id = get_current_tenant_id()
    dt_start = datetime.combine(start_date, datetime.min.time())
    dt_end = datetime.combine(end_date, datetime.max.time())

    doctor_role = Role.query.filter(Role.name.ilike('Doctor')).first()
    if doctor_role:
        vets = (
            User.query_active().filter_by(clinic_id=tenant_id, is_active=True)
            .join(UserRole, User.id == UserRole.user_id)
            .filter(UserRole.role_id == doctor_role.id)
            .all()
        )
    else:
        vets = []

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Veterinarian', 'Email', 'Consultations in Period', 'Total Invoiced Amount'])
    for vet in vets:
        vet_apps = (
            tenant_filter(Appointment.query_active(), Appointment)
            .filter(Appointment.doctor_id == vet.id)
            .filter(Appointment.appointment_date >= start_date, Appointment.appointment_date <= end_date)
            .count()
        )
        vet_billed = (
            db.session.query(func.coalesce(func.sum(Invoice.total_amount), Decimal('0.00')))
            .filter(Invoice.doctor_id == vet.id, Invoice.clinic_id == tenant_id, Invoice.deleted_at.is_(None), Invoice.is_void == False)
            .filter(Invoice.issue_date >= dt_start, Invoice.issue_date <= dt_end)
            .scalar() or Decimal('0.00')
        )
        writer.writerow([vet.name, vet.email, vet_apps, f"{vet_billed:.2f}"])

    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': f'attachment; filename=veterinarians_report_{start_date}_{end_date}.csv'},
    )


@reports_bp.route('/export/stock/csv')
@login_required
@staff_required
def export_stock_csv():
    tenant_id = get_current_tenant_id()
    batches_subq = (
        db.session.query(
            MedicineBatch.medicine_id,
            func.coalesce(func.sum(MedicineBatch.quantity_remaining), 0).label('total_qty'),
        )
        .filter(MedicineBatch.deleted_at.is_(None))
        .group_by(MedicineBatch.medicine_id)
        .subquery()
    )

    medicines = (
        tenant_filter(Medicine.query_active(), Medicine)
        .outerjoin(batches_subq, Medicine.id == batches_subq.c.medicine_id)
        .add_columns(func.coalesce(batches_subq.c.total_qty, 0).label('stock_qty'))
        .order_by(Medicine.name.asc())
        .all()
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Medicine Name', 'Category', 'Unit', 'Available Stock', 'Min Alert Threshold', 'Unit Base Price', 'Stock Value', 'Status'])
    for med, qty in medicines:
        val = (Decimal(qty) * Decimal(str(med.base_price or 0.00))).quantize(Decimal('0.01'))
        status = 'LOW STOCK ALERT' if int(qty) <= (med.minimum_stock or 0) else 'Normal'
        writer.writerow([med.name, med.category or '', med.unit or '', qty, med.minimum_stock, f"{med.base_price:.2f}", f"{val:.2f}", status])

    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': f'attachment; filename=inventory_stock_valuation_{date.today()}.csv'},
    )


@reports_bp.route('/export/summary/pdf')
@login_required
@staff_required
def export_summary_pdf():
    start_date, end_date = _parse_date_range()
    tenant_id = get_current_tenant_id()
    clinic = Clinic.query.get(tenant_id) if tenant_id else None
    currency = clinic.currency if clinic and getattr(clinic, 'currency', None) else 'PKR'

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    target_dir = Path(current_app.root_path).parent / 'storage' / 'reports'
    target_dir.mkdir(parents=True, exist_ok=True)
    pdf_filename = f"Clinic_Executive_Report_{start_date}_{end_date}.pdf"
    pdf_path = target_dir / pdf_filename

    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('RepTitle', parent=styles['Heading1'], fontSize=16, leading=20, textColor=colors.HexColor('#0d6efd'))
    h2_style = ParagraphStyle('RepH2', parent=styles['Heading2'], fontSize=12, leading=15, textColor=colors.HexColor('#212529'))
    normal = styles['Normal']
    normal.fontSize = 9
    normal.leading = 12

    story = []
    clinic_name = clinic.name if clinic else "Veterinary Clinic"
    story.append(Paragraph(f"<b>{clinic_name}</b>", title_style))
    story.append(Paragraph(f"Executive Financial & Clinical Performance Report ({start_date.strftime('%B %d, %Y')} – {end_date.strftime('%B %d, %Y')})", h2_style))
    story.append(Spacer(1, 12))

    # Overview Totals
    dt_start = datetime.combine(start_date, datetime.min.time())
    dt_end = datetime.combine(end_date, datetime.max.time())
    rev = db.session.query(func.coalesce(func.sum(Payment.amount), Decimal('0.00'))).join(Invoice, Payment.invoice_id == Invoice.id).filter(Payment.deleted_at.is_(None), Invoice.clinic_id == tenant_id, Payment.payment_date >= dt_start, Payment.payment_date <= dt_end).scalar() or Decimal('0.00')
    inv = db.session.query(func.coalesce(func.sum(Invoice.total_amount), Decimal('0.00'))).filter(Invoice.deleted_at.is_(None), Invoice.is_void == False, Invoice.clinic_id == tenant_id, Invoice.issue_date >= dt_start, Invoice.issue_date <= dt_end).scalar() or Decimal('0.00')
    out = db.session.query(func.coalesce(func.sum(Invoice.total_amount - Invoice.paid_amount), Decimal('0.00'))).filter(Invoice.deleted_at.is_(None), Invoice.is_void == False, Invoice.clinic_id == tenant_id, Invoice.status.in_(['Unpaid', 'Partially-Paid'])).scalar() or Decimal('0.00')
    apps = tenant_filter(Appointment.query_active(), Appointment).filter(Appointment.appointment_date >= start_date, Appointment.appointment_date <= end_date).count()

    summary_data = [
        ['Metric', 'Value'],
        ['Total Collections / Revenue Received', f"{currency} {rev:.2f}"],
        ['Total Clinical Invoices Issued', f"{currency} {inv:.2f}"],
        ['Outstanding Accounts Receivable (Balance Due)', f"{currency} {out:.2f}"],
        ['Total Consultations Conducted', str(apps)],
    ]
    summary_table = Table(summary_data, colWidths=[250, 250])
    summary_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0d6efd')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, -1), 'Helvetica-Bold'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#dee2e6')),
    ]))
    story.append(summary_table)
    story.append(Spacer(1, 16))

    doc.build(story)

    return send_file(
        pdf_path,
        mimetype='application/pdf',
        as_attachment=True,
        download_name=pdf_filename,
    )
