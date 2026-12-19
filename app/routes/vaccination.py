from datetime import date

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import login_required

from app.extensions import db
from app.forms.fields import hydrate_lookup_choice, resolve_tenant_record
from app.forms.vaccination import DewormingRecordForm, VaccinationRecordForm
from app.models import (
    DewormingRecord,
    Pet,
    User,
    VaccinationRecord,
    VaccinationReminder,
    VaccineCatalog,
    log_activity,
)
from app.utils.decorators import doctor_required
from app.utils.staff import get_doctor_choices
from app.utils.tenant import scope_pet_related_query, tenant_filter

vaccination_bp = Blueprint('vaccination', __name__, url_prefix='/vaccination')


@vaccination_bp.route('/')
@login_required
def index():
    tab = request.args.get('tab', 'vaccines')
    page = request.args.get('page', 1, type=int)

    if tab == 'deworming':
        q = scope_pet_related_query(DewormingRecord.query_active(), DewormingRecord.pet_id)
        pagination = q.order_by(DewormingRecord.administration_date.desc()).paginate(page=page, per_page=15, error_out=False)
    elif tab == 'reminders':
        q = scope_pet_related_query(VaccinationReminder.query, VaccinationReminder.pet_id)
        pagination = q.order_by(VaccinationReminder.reminder_date.asc()).paginate(page=page, per_page=15, error_out=False)
    else:
        q = scope_pet_related_query(VaccinationRecord.query_active(), VaccinationRecord.pet_id)
        pagination = q.order_by(VaccinationRecord.administration_date.desc()).paginate(page=page, per_page=15, error_out=False)

    return render_template('vaccination/index.html', pagination=pagination, current_tab=tab)


@vaccination_bp.route('/new', methods=['GET', 'POST'])
@login_required
@doctor_required
def create():
    form = VaccinationRecordForm()
    if not VaccineCatalog.query_active().first():
        default_vaxes = [
            VaccineCatalog(name='Rabies Vaccine (Annual)', manufacturer='Zoetis', validity_months=12, description='Target: Canine, Feline'),
            VaccineCatalog(name='DHPP 5-in-1 (Canine Core)', manufacturer='Merck', validity_months=12, description='Target: Canine'),
            VaccineCatalog(name='FVRCP 3-in-1 (Feline Core)', manufacturer='Boehringer Ingelheim', validity_months=12, description='Target: Feline'),
            VaccineCatalog(name='Bordetella (Kennel Cough)', manufacturer='Zoetis', validity_months=6, description='Target: Canine'),
        ]
        db.session.add_all(default_vaxes)
        db.session.commit()

    form.doctor_id.choices = get_doctor_choices()

    pre_pet = request.args.get('pet_id', type=int)
    if pre_pet and request.method == 'GET':
        form.pet_id.data = pre_pet
        form.administration_date.data = date.today()

    hydrate_lookup_choice(form.pet_id, Pet, lambda p: f"{p.name} ({p.species.name})")
    hydrate_lookup_choice(form.vaccine_id, VaccineCatalog, lambda v: f"{v.name} ({v.manufacturer or 'General'})")

    if form.validate_on_submit():
        pet = resolve_tenant_record(Pet, form.pet_id.data)
        vaccine = resolve_tenant_record(VaccineCatalog, form.vaccine_id.data)
        if not pet or not vaccine:
            flash('Selected pet or vaccine was not found or access denied.', 'danger')
            return render_template('vaccination/form.html', form=form, title='Administer Vaccination'), 403
        record = VaccinationRecord(
            pet_id=pet.id,
            vaccine_id=vaccine.id,
            doctor_id=form.doctor_id.data,
            administration_date=form.administration_date.data,
            dose_number=form.dose_number.data,
            batch_number=form.batch_number.data,
            next_due_date=form.next_due_date.data,
            site_of_administration=form.site_of_administration.data,
            reaction=form.reaction.data,
            notes=form.notes.data
        )
        db.session.add(record)
        db.session.flush()

        # If next due date is provided, create automated reminder
        if record.next_due_date:
            reminder = VaccinationReminder(
                pet_id=record.pet_id,
                vaccine_id=record.vaccine_id,
                reminder_date=record.next_due_date,
                status='Pending',
                notes=f'Dose #{record.dose_number + 1} booster reminder'
            )
            db.session.add(reminder)

        log_activity('CREATE', 'VaccinationRecord', record.id, f'Administered vaccine ID {record.vaccine_id} to Pet ID {record.pet_id}')
        db.session.commit()

        flash('Vaccination record created and booster reminder scheduled.', 'success')
        return redirect(url_for('pets.view', id=record.pet_id))

    return render_template('vaccination/form.html', form=form, title='Administer Vaccination')


@vaccination_bp.route('/deworming/new', methods=['GET', 'POST'])
@login_required
@doctor_required
def create_deworming():
    form = DewormingRecordForm()
    form.doctor_id.choices = [(0, '-- None / Assistant --')] + get_doctor_choices()

    pre_pet = request.args.get('pet_id', type=int)
    if pre_pet and request.method == 'GET':
        form.pet_id.data = pre_pet
        form.administration_date.data = date.today()

    hydrate_lookup_choice(form.pet_id, Pet, lambda p: f"{p.name} ({p.species.name})")

    if form.validate_on_submit():
        pet = resolve_tenant_record(Pet, form.pet_id.data)
        if not pet:
            flash('Selected pet was not found or access denied.', 'danger')
            return render_template('vaccination/deworming_form.html', form=form), 403
        doc_id = form.doctor_id.data if form.doctor_id.data and form.doctor_id.data > 0 else None
        record = DewormingRecord(
            pet_id=pet.id,
            doctor_id=doc_id,
            medication_name=form.medication_name.data.strip(),
            administration_date=form.administration_date.data,
            dosage=form.dosage.data,
            next_due_date=form.next_due_date.data,
            notes=form.notes.data
        )
        db.session.add(record)
        log_activity('CREATE', 'DewormingRecord', record.id, f'Dewormed Pet ID {record.pet_id} with {record.medication_name}')
        db.session.commit()

        flash('Deworming record saved successfully.', 'success')
        return redirect(url_for('pets.view', id=record.pet_id))

    return render_template('vaccination/deworming_form.html', form=form)

