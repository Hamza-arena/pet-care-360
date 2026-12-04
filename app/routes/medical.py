try:
    from datetime import UTC, datetime
except ImportError:
    from datetime import datetime, timezone
    UTC = timezone.utc

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.forms.fields import hydrate_lookup_choice, resolve_tenant_record
from app.forms.medical import MedicalAttachmentForm, MedicalRecordForm, PrescriptionItemForm
from app.models import (
    Appointment,
    Diagnosis,
    MedicalRecord,
    MedicalRecordAttachment,
    MedicalRecordDiagnosis,
    Medicine,
    Pet,
    Prescription,
    PrescriptionItem,
    Treatment,
    log_activity,
)
from app.services.charges import create_charge_from_appointment
from app.utils.decorators import doctor_required
from app.utils.tenant import (
    assert_pet_owner_access,
    assert_tenant_access,
    get_current_clinic,
    get_current_tenant_id,
    scope_pet_related_query,
    tenant_filter,
)
from app.utils.uploads import validate_and_save_upload

medical_bp = Blueprint('medical', __name__, url_prefix='/medical')


@medical_bp.route('/')
@login_required
def index():
    page = request.args.get('page', 1, type=int)
    search_q = request.args.get('q', '').strip()

    query = tenant_filter(MedicalRecord.query_active(), MedicalRecord)
    query = scope_pet_related_query(query, MedicalRecord.pet_id)
    if search_q:
        search_filter = f"%{search_q}%"
        query = query.join(Pet).filter(
            (Pet.name.ilike(search_filter)) |
            (MedicalRecord.chief_complaint.ilike(search_filter))
        )

    pagination = query.order_by(MedicalRecord.visit_date.desc()).paginate(page=page, per_page=12, error_out=False)
    return render_template('medical/index.html', pagination=pagination, search_q=search_q)


@medical_bp.route('/new', methods=['GET', 'POST'])
@login_required
@doctor_required
def create():
    pet_id = request.args.get('pet_id', type=int)
    appointment_id = request.args.get('appointment_id', type=int)

    if not pet_id and appointment_id:
        apt = Appointment.query_active().filter_by(id=appointment_id).first()
        if apt:
            pet_id = apt.pet_id

    pet = Pet.query_active().filter_by(id=pet_id).first_or_404() if pet_id else None

    form = MedicalRecordForm()
    hydrate_lookup_choice(form.diagnosis_id, Diagnosis, lambda d: f"{d.name} ({d.code or 'No code'})")

    if form.validate_on_submit():
        diag = resolve_tenant_record(Diagnosis, form.diagnosis_id.data) if form.diagnosis_id.data else None
        try:
            with db.session.begin_nested():
                record = MedicalRecord(
                    clinic_id=get_current_tenant_id(),
                    pet_id=pet.id,
                    appointment_id=appointment_id,
                    doctor_id=current_user.id,
                    visit_date=datetime.now(UTC),
                    chief_complaint=form.chief_complaint.data,
                    examination_notes=form.examination_notes.data,
                    temperature=form.temperature.data,
                    weight=form.weight.data,
                    heart_rate=form.heart_rate.data,
                    respiratory_rate=form.respiratory_rate.data,
                    blood_pressure=form.blood_pressure.data,
                    follow_up_date=form.follow_up_date.data,
                    follow_up_notes=form.follow_up_notes.data,
                )
                db.session.add(record)
                db.session.flush()

                # Update pet weight if recorded
                if form.weight.data:
                    pet.weight = form.weight.data

                # Link diagnosis if chosen
                if diag:
                    rec_diag = MedicalRecordDiagnosis(
                        medical_record_id=record.id,
                        diagnosis_id=diag.id,
                        diagnosis_type='Primary',
                    )
                    db.session.add(rec_diag)

                # Add initial treatment if provided
                if form.treatment_description.data:
                    treatment = Treatment(
                        medical_record_id=record.id,
                        treatment_type='Clinical Intervention',
                        description=form.treatment_description.data,
                        status='Active',
                    )
                    db.session.add(treatment)

                # Mark appointment as completed if linked
                if appointment_id:
                    apt = Appointment.query_active().filter_by(id=appointment_id).first()
                    if apt:
                        apt.status = 'Completed'
                        create_charge_from_appointment(apt, created_by=current_user.id)

                log_activity('CREATE', 'MedicalRecord', record.id, f'Recorded clinical visit for {pet.name}')
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        flash(f'Medical examination record created for {pet.name}.', 'success')
        return redirect(url_for('medical.view', id=record.id))

    return render_template('medical/form.html', form=form, pet=pet, appointment_id=appointment_id)


@medical_bp.route('/<int:id>')
@login_required
def view(id):
    record = MedicalRecord.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(record)
    assert_pet_owner_access(record)
    rx_form = PrescriptionItemForm()
    attachment_form = MedicalAttachmentForm()
    
    # Populate prescription medicines dropdown
    # Medicine lookup is backed by /lookup/medicine
    has_medicines = tenant_filter(Medicine.query_active(), Medicine).first() is not None
    hydrate_lookup_choice(rx_form.medicine_id, Medicine, lambda m: f"{m.name} ({m.strength or m.unit}) - PKR {m.base_price:.2f}")

    # Get or create active prescription for this visit
    active_rx = record.prescriptions.filter_by(deleted_at=None).first()
    attachments = record.attachments.all()

    return render_template(
        'medical/view.html',
        record=record,
        rx_form=rx_form,
        attachment_form=attachment_form,
        active_rx=active_rx,
        attachments=attachments,
        has_medicines=has_medicines
    )


@medical_bp.route('/<int:id>/attachments/upload', methods=['POST'])
@login_required
@doctor_required
def upload_attachment(id):
    record = MedicalRecord.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(record)
    assert_pet_owner_access(record)
    form = MedicalAttachmentForm()
    if form.validate_on_submit():
        from pathlib import Path
        upload_dir = Path(current_app.root_path) / 'static' / 'uploads' / 'attachments'
        saved_name = validate_and_save_upload(
            form.file.data,
            upload_dir,
            allowed_extensions={'png', 'jpg', 'jpeg', 'webp', 'pdf'},
            max_size=10 * 1024 * 1024
        )
        attachment = MedicalRecordAttachment(
            medical_record_id=record.id,
            file_name=form.file.data.filename,
            file_path=saved_name,
            file_type=form.file_type.data,
            notes=form.notes.data.strip() if form.notes.data else None,
            uploaded_by=current_user.id
        )
        db.session.add(attachment)
        log_activity('UPLOAD', 'MedicalRecordAttachment', None, f'Uploaded {attachment.file_type} for Record #{record.id}')
        db.session.commit()
        flash('Diagnostic attachment uploaded successfully.', 'success')
    else:
        flash('Failed to upload attachment. Ensure file is PNG, JPG, or PDF under 10MB.', 'danger')
    return redirect(url_for('medical.view', id=record.id))


@medical_bp.route('/attachments/<int:id>/delete', methods=['POST'])
@login_required
@doctor_required
def delete_attachment(id):
    attachment = db.session.get(MedicalRecordAttachment, id)
    if not attachment:
        flash('Attachment not found.', 'danger')
        return redirect(url_for('medical.index'))
    rec_id = attachment.medical_record_id
    db.session.delete(attachment)
    db.session.commit()
    flash('Attachment removed successfully.', 'info')
    return redirect(url_for('medical.view', id=rec_id))


@medical_bp.route('/<int:id>/prescriptions/print')
@login_required
def print_prescription(id):
    record = MedicalRecord.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(record)
    assert_pet_owner_access(record)
    active_rx = record.prescriptions.filter_by(deleted_at=None).first()
    clinic = record.clinic or get_current_clinic()
    return render_template(
        'medical/prescription_print.html',
        record=record,
        prescription=active_rx,
        clinic=clinic
    )



@medical_bp.route('/<int:id>/prescriptions/add', methods=['POST'])
@login_required
@doctor_required
def add_prescription_item(id):
    record = MedicalRecord.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(record)
    assert_pet_owner_access(record)
    form = PrescriptionItemForm()

    if form.validate_on_submit():
        medicine = resolve_tenant_record(Medicine, form.medicine_id.data)
        if not medicine:
            flash('Selected medicine was not found or access denied.', 'danger')
            return redirect(url_for('medical.view', id=record.id)), 403
        # Find or create prescription container
        prescription = record.prescriptions.filter_by(deleted_at=None).first()
        if not prescription:
            prescription = Prescription(
                medical_record_id=record.id,
                doctor_id=current_user.id,
                status='Active'
            )
            db.session.add(prescription)
            db.session.flush()

        item = PrescriptionItem(
            prescription_id=prescription.id,
            medicine_id=medicine.id,
            dosage=form.dosage.data,
            frequency=form.frequency.data,
            duration=form.duration.data,
            quantity=form.quantity.data,
            instructions=form.instructions.data
        )
        db.session.add(item)
        log_activity('CREATE', 'PrescriptionItem', item.id, f'Added {item.quantity}x Med ID {item.medicine_id} to Record #{record.id}')
        db.session.commit()
        flash('Medication added to prescription.', 'success')
    else:
        for field_name, errors in form.errors.items():
            label = getattr(form, field_name).label.text if hasattr(form, field_name) else field_name
            for err in errors:
                flash(f'{label}: {err}', 'danger')

    return redirect(url_for('medical.view', id=record.id))


@medical_bp.route('/<int:id>/delete', methods=['POST'])
@login_required
@doctor_required
def delete(id):
    record = MedicalRecord.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(record)
    assert_pet_owner_access(record)
    record.soft_delete(user_id=current_user.id)
    log_activity('DELETE', 'MedicalRecord', record.id, f'Soft-deleted medical record #{record.id}')
    db.session.commit()

    flash(f'Medical record #{record.id} moved to Recycle Bin.', 'warning')
    return redirect(url_for('medical.index'))

