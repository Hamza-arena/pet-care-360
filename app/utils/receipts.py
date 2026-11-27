import os
from datetime import datetime
from pathlib import Path

from flask import current_app
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch, mm
from reportlab.platypus import (
    HRFlowable,
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


def get_receipt_storage_dir(date_obj=None):
    """Return the absolute path to the local receipts storage directory YYYY/MM."""
    if date_obj is None:
        date_obj = datetime.now()
    year_str = date_obj.strftime('%Y')
    month_str = date_obj.strftime('%m')

    # Allow configuration via environment, defaulting to project root /storage/receipts/YYYY/MM
    base_storage = os.environ.get('RECEIPTS_STORAGE_PATH')
    if not base_storage:
        base_storage = Path(current_app.root_path).parent / 'storage' / 'receipts'
    else:
        base_storage = Path(base_storage)

    target_dir = base_storage / year_str / month_str
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir


def generate_invoice_pdf(invoice, layout='a4', force_regenerate=False):
    """Generate a pixel-perfect, server-side immutable PDF for an invoice/receipt.

    Supports:
    - 'a4': Standard clinical invoice / receipt.
    - 'thermal': 80mm roll format for thermal receipt printers.

    Returns the absolute path to the generated PDF.
    """
    issue_dt = invoice.issue_date or datetime.now()
    target_dir = get_receipt_storage_dir(issue_dt)

    safe_inv_num = invoice.invoice_number.replace('/', '_').replace('\\', '_')
    filename = f"{safe_inv_num}_{layout}.pdf"
    pdf_path = target_dir / filename

    # Immutable snapshot rule: If PDF already exists and not forced, return cached snapshot
    if pdf_path.exists() and not force_regenerate and not invoice.is_void:
        return str(pdf_path)

    clinic = invoice.clinic
    currency = clinic.currency if clinic and getattr(clinic, 'currency', None) else 'PKR'

    styles = getSampleStyleSheet()
    normal_style = styles['Normal']
    normal_style.fontSize = 9
    normal_style.leading = 12

    bold_style = ParagraphStyle(
        'BoldSmall',
        parent=normal_style,
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=12
    )

    title_style = ParagraphStyle(
        'ReceiptTitle',
        parent=styles['Heading1'],
        fontName='Helvetica-Bold',
        fontSize=15 if layout == 'a4' else 12,
        leading=18 if layout == 'a4' else 14,
        textColor=colors.HexColor('#0d6efd')
    )

    small_muted = ParagraphStyle(
        'SmallMuted',
        parent=normal_style,
        fontSize=8,
        leading=10,
        textColor=colors.HexColor('#6c757d')
    )

    if layout == 'thermal':
        # 80mm thermal paper width (~226 points), dynamic estimated height
        page_width = 80 * mm
        page_height = 240 * mm  # Scrollable roll height
        margin = 4 * mm
        doc = SimpleDocTemplate(
            str(pdf_path),
            pagesize=(page_width, page_height),
            leftMargin=margin,
            rightMargin=margin,
            topMargin=margin,
            bottomMargin=margin,
        )
        content_width = page_width - (2 * margin)
    else:
        # Standard A4 layout
        doc = SimpleDocTemplate(
            str(pdf_path),
            pagesize=A4,
            leftMargin=36,
            rightMargin=36,
            topMargin=36,
            bottomMargin=36,
        )
        content_width = A4[0] - 72

    story = []

    # 1. Clinic Header
    clinic_name = clinic.name if clinic else 'Veterinary Care Clinic'
    clinic_phone = clinic.phone if clinic else ''
    clinic_address = clinic.address if clinic else ''
    clinic_city = clinic.city if clinic else ''
    clinic_license = clinic.license_number if clinic and clinic.license_number else ''

    header_text = f"<b>{clinic_name}</b><br/>"
    if clinic_address or clinic_city:
        header_text += f"{clinic_address}{', ' + clinic_city if clinic_city else ''}<br/>"
    if clinic_phone:
        header_text += f"Phone: {clinic_phone}<br/>"
    if clinic_license:
        header_text += f"Lic/Reg #: {clinic_license}"

    header_para = Paragraph(header_text, normal_style)

    logo_path = None
    if clinic and clinic.logo_filename:
        possible_logo = Path(current_app.root_path) / 'static' / 'uploads' / 'clinic' / clinic.logo_filename
        if possible_logo.exists():
            logo_path = str(possible_logo)

    if layout == 'a4':
        title_para = Paragraph("<b>OFFICIAL INVOICE / RECEIPT</b>", title_style)
        inv_meta = f"<b>Invoice #:</b> {invoice.invoice_number}<br/>"
        inv_meta += f"<b>Date:</b> {issue_dt.strftime('%d-%b-%Y %I:%M %p')}<br/>"
        status_color = '#198754' if invoice.status == 'Paid' else ('#dc3545' if invoice.is_void else '#fd7e14')
        status_label = 'VOID / CANCELLED' if invoice.is_void else invoice.status.upper()
        inv_meta += f"<b>Status:</b> <font color='{status_color}'><b>{status_label}</b></font>"

        if logo_path:
            try:
                logo_img = Image(logo_path, width=1.4 * inch, height=0.6 * inch)
                header_table = Table(
                    [[logo_img, header_para, Paragraph(inv_meta, normal_style)]],
                    colWidths=[1.5 * inch, 3.0 * inch, content_width - 4.5 * inch]
                )
            except Exception:
                header_table = Table(
                    [[header_para, Paragraph(inv_meta, normal_style)]],
                    colWidths=[3.5 * inch, content_width - 3.5 * inch]
                )
        else:
            header_table = Table(
                [[header_para, Paragraph(inv_meta, normal_style)]],
                colWidths=[3.5 * inch, content_width - 3.5 * inch]
            )

        header_table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(header_table)
    else:
        # Thermal compact centered header
        thermal_header = Paragraph(f"<font size=11><b>{clinic_name}</b></font><br/>{clinic_address}<br/>Tel: {clinic_phone}", ParagraphStyle('CenterH', parent=normal_style, alignment=1))
        story.append(thermal_header)
        story.append(Spacer(1, 4))
        inv_thermal = f"<b>INV #:</b> {invoice.invoice_number} | <b>Date:</b> {issue_dt.strftime('%d/%m/%y %H:%M')}<br/><b>Status:</b> {invoice.status.upper()}"
        story.append(Paragraph(inv_thermal, small_muted))

    story.append(Spacer(1, 8))
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor('#0d6efd' if layout == 'a4' else '#333333')))
    story.append(Spacer(1, 8))

    # 2. Patient, Owner & Veterinarian Information
    owner_name = invoice.owner.full_name if invoice.owner else 'Direct Counter Sale'
    owner_phone = invoice.owner.phone if invoice.owner else 'N/A'
    pet_name = invoice.pet.name if invoice.pet else 'General Patient'
    pet_species = invoice.pet.species.name if invoice.pet and invoice.pet.species else 'N/A'
    vet_name = f"Dr. {invoice.doctor.first_name} {invoice.doctor.last_name}" if invoice.doctor else (
        f"Dr. {invoice.appointment.doctor.first_name} {invoice.appointment.doctor.last_name}" if invoice.appointment and invoice.appointment.doctor else "Attending Veterinarian"
    )

    if layout == 'a4':
        client_info = f"<b>Pet Owner:</b> {owner_name}<br/><b>Contact:</b> {owner_phone}"
        patient_info = f"<b>Patient Pet:</b> {pet_name}<br/><b>Species:</b> {pet_species}"
        vet_info = f"<b>Veterinarian:</b> {vet_name}"

        info_table = Table(
            [[Paragraph(client_info, normal_style), Paragraph(patient_info, normal_style), Paragraph(vet_info, normal_style)]],
            colWidths=[content_width / 3.0, content_width / 3.0, content_width / 3.0]
        )
        info_table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f8f9fa')),
            ('PADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(info_table)
    else:
        story.append(Paragraph(f"<b>Owner:</b> {owner_name} ({owner_phone})", normal_style))
        story.append(Paragraph(f"<b>Pet:</b> {pet_name} [{pet_species}] &bull; <b>Vet:</b> {vet_name}", normal_style))

    story.append(Spacer(1, 10))

    # 3. Line Items Table
    items_data = []
    if layout == 'a4':
        items_data.append([
            Paragraph("<b>#</b>", bold_style),
            Paragraph("<b>Service / Medication Description</b>", bold_style),
            Paragraph("<b>Type</b>", bold_style),
            Paragraph("<b>Qty</b>", bold_style),
            Paragraph(f"<b>Price ({currency})</b>", bold_style),
            Paragraph(f"<b>Total ({currency})</b>", bold_style),
        ])
    else:
        items_data.append([
            Paragraph("<b>Item</b>", bold_style),
            Paragraph("<b>Qty</b>", bold_style),
            Paragraph(f"<b>Total ({currency})</b>", bold_style),
        ])

    idx = 1
    for item in invoice.items:
        desc = item.description or 'Clinical Service'
        itype = item.item_type or 'Service'
        qty = item.quantity
        uprice = f"{item.unit_price:.2f}"
        tprice = f"{item.total_price:.2f}"

        if layout == 'a4':
            items_data.append([
                Paragraph(str(idx), normal_style),
                Paragraph(desc, normal_style),
                Paragraph(itype, small_muted),
                Paragraph(str(qty), normal_style),
                Paragraph(uprice, normal_style),
                Paragraph(tprice, normal_style),
            ])
        else:
            items_data.append([
                Paragraph(f"{desc}", normal_style),
                Paragraph(str(qty), normal_style),
                Paragraph(tprice, normal_style),
            ])
        idx += 1

    if layout == 'a4':
        col_w = [0.4 * inch, 3.2 * inch, 1.0 * inch, 0.6 * inch, 1.0 * inch, content_width - (6.2 * inch)]
    else:
        col_w = [content_width * 0.60, content_width * 0.15, content_width * 0.25]

    table = Table(items_data, colWidths=col_w)
    table_style = [
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('LINEBELOW', (0, 0), (-1, 0), 1, colors.HexColor('#0d6efd' if layout == 'a4' else '#333333')),
        ('LINEBELOW', (0, 1), (-1, -1), 0.5, colors.HexColor('#e9ecef')),
    ]
    if layout == 'a4':
        table_style.append(('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f1f3f5')))
    table.setStyle(TableStyle(table_style))
    story.append(table)
    story.append(Spacer(1, 8))

    # 4. Financial Totals & Payments
    subtotal = f"{invoice.subtotal:.2f}"
    discount = f"{invoice.discount_amount:.2f}"
    tax = f"{invoice.tax_amount:.2f}"
    total = f"{invoice.total_amount:.2f}"
    paid = f"{invoice.paid_amount:.2f}"
    balance = f"{max(0.0, float(invoice.balance_due)):.2f}"

    totals_text = (
        f"<b>Subtotal:</b> {currency} {subtotal}<br/>"
        f"<b>Discount:</b> -{currency} {discount}<br/>"
        f"<b>Sales Tax:</b> +{currency} {tax}<br/>"
        f"<font size=11 color='#0d6efd'><b>Grand Total: {currency} {total}</b></font><br/>"
        f"<b>Amount Paid:</b> {currency} {paid}<br/>"
        f"<b>Balance Due:</b> <font color='{'#dc3545' if float(invoice.balance_due) > 0 else '#198754'}'><b>{currency} {balance}</b></font>"
    )

    payments_list = []
    for p in invoice.payments:
        pm_name = p.method.name if p.method else 'Cash'
        payments_list.append(f"&bull; {p.payment_date.strftime('%d-%b %H:%M')}: {currency} {p.amount:.2f} via {pm_name}")
    payments_summary = "<br/>".join(payments_list) if payments_list else "No recorded payments yet."

    if layout == 'a4':
        totals_table = Table(
            [[
                Paragraph(f"<b>Payment History:</b><br/>{payments_summary}", normal_style),
                Paragraph(totals_text, ParagraphStyle('Tot', parent=normal_style, alignment=2))
            ]],
            colWidths=[content_width * 0.55, content_width * 0.45]
        )
        totals_table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('BACKGROUND', (1, 0), (1, 0), colors.HexColor('#f8f9fa')),
            ('PADDING', (0, 0), (-1, -1), 8),
            ('BOX', (1, 0), (1, 0), 0.5, colors.HexColor('#dee2e6')),
        ]))
        story.append(KeepTogether(totals_table))
    else:
        story.append(Spacer(1, 4))
        story.append(Paragraph(totals_text, ParagraphStyle('TotT', parent=normal_style, alignment=2)))

    # 5. Receipt Footer & Policy Notice
    story.append(Spacer(1, 14))
    footer_text = clinic.receipt_footer if clinic and clinic.receipt_footer else (
        "Thank you for trusting our Veterinary Clinic with your pet's healthcare! "
        "Medications once dispensed cannot be returned. For clinical emergencies, contact clinic reception."
    )
    story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor('#dee2e6')))
    story.append(Spacer(1, 4))
    story.append(Paragraph(footer_text, ParagraphStyle('Foot', parent=small_muted, alignment=1)))

    if invoice.is_void:
        story.append(Spacer(1, 8))
        story.append(Paragraph(f"<font color='red'><b>VOID INVOICE NOTICE:</b> This invoice was marked VOID. Reason: {invoice.void_reason or 'Accounting adjustment'}.</font>", small_muted))

    # Build PDF document
    doc.build(story)

    # Store relative path in database
    rel_path = f"storage/receipts/{issue_dt.strftime('%Y')}/{issue_dt.strftime('%m')}/{filename}"
    invoice.receipt_pdf_path = rel_path
    invoice.receipt_generated_at = datetime.now()

    return str(pdf_path)
