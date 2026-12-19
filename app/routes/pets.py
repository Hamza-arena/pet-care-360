import os

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from app.extensions import db
from app.forms.fields import hydrate_lookup_choice, resolve_tenant_record
from app.forms.owners import OwnerForm
from app.forms.pets import AllergyForm, PetForm
from app.routes.owners import find_duplicate_owners_by_phone
from app.models import (
    Allergy,
    Breed,
    Invoice,
    LabOrder,
    MedicalRecord,
    Owner,
    Pet,
    Species,
    VaccinationRecord,
    log_activity,
)
from sqlalchemy import func
from app.utils.decorators import staff_required
from app.utils.redirects import append_query_param, get_safe_next_url
from app.utils.subscription import check_pet_quota
from app.utils.tenant import assert_tenant_access, get_current_clinic, get_current_tenant_id, tenant_filter
from app.utils.uploads import validate_and_save_upload

pets_bp = Blueprint('pets', __name__, url_prefix='/pets')


@pets_bp.route('/')
@login_required
def index():
    page = request.args.get('page', 1, type=int)
    search_q = request.args.get('q', '').strip()
    species_id = request.args.get('species_id', type=int)

    query = tenant_filter(Pet.query_active(), Pet)
    if current_user.has_role('User'):
        owner_profile = current_user.owner_profile
        if owner_profile:
            query = query.filter(Pet.owner_id == owner_profile.id)
        else:
            query = query.filter(Pet.id == -1)
    if search_q:
        search_filter = f"%{search_q}%"
        query = query.filter(
            (Pet.name.ilike(search_filter)) |
            (Pet.microchip_number.ilike(search_filter)) |
            (Pet.color.ilike(search_filter))
        )
    if species_id:
        query = query.filter(Pet.species_id == species_id)

    pagination = query.order_by(Pet.created_at.desc()).paginate(page=page, per_page=12, error_out=False)
    species_list = Species.query_active().all()

    return render_template(
        'pets/index.html',
        pagination=pagination,
        search_q=search_q,
        species_list=species_list,
        selected_species=species_id
    )


@pets_bp.route('/new', methods=['GET', 'POST'])
@login_required
@staff_required
def create():
    form = PetForm()
    next_url = get_safe_next_url()
    form.species_id.choices = [(s.id, s.name) for s in Species.query_active().order_by(Species.name).all()]

    # Pre-select owner if passed via query string
    pre_owner = request.args.get('owner_id', type=int)
    if pre_owner and request.method == 'GET':
        form.owner_id.data = pre_owner

    hydrate_lookup_choice(form.owner_id, Owner, lambda o: f"{o.full_name} ({o.phone})")
    hydrate_lookup_choice(form.breed_id, Breed, lambda b: b.name)

    if form.validate_on_submit():
        owner = resolve_tenant_record(Owner, form.owner_id.data)
        if not owner:
            flash('Selected pet owner was not found or access denied.', 'danger')
            return render_template('pets/form.html', form=form, title='Add New Pet'), 403
        clinic = get_current_clinic()
        current_count = tenant_filter(Pet.query_active(), Pet).count()
        check_pet_quota(clinic, current_count)

        breed = resolve_tenant_record(Breed, form.breed_id.data) if form.breed_id.data else None
        breed_val = breed.id if breed else None

        photo_filename = None
        if form.photo.data:
            from pathlib import Path
            upload_dir = Path(current_app.root_path) / 'static' / 'uploads' / 'pets'
            photo_filename = validate_and_save_upload(form.photo.data, upload_dir)

        pet = Pet(
            name=form.name.data.strip(),
            owner_id=form.owner_id.data,
            species_id=form.species_id.data,
            breed_id=breed_val,
            gender=form.gender.data,
            status=form.status.data or 'Active',
            date_of_birth=form.date_of_birth.data,
            color=form.color.data.strip() if form.color.data else None,
            weight=form.weight.data,
            microchip_number=form.microchip_number.data.strip() if form.microchip_number.data else None,
            is_neutered=form.is_neutered.data,
            insurance_number=form.insurance_number.data.strip() if form.insurance_number.data else None,
            photo_filename=photo_filename,
            notes=form.notes.data
        )
        db.session.add(pet)
        db.session.flush()

        log_activity('CREATE', 'Pet', pet.id, f'Registered pet {pet.name} for Owner ID {pet.owner_id}')
        db.session.commit()

        flash(f'Pet "{pet.name}" has been successfully added to the system!', 'success')
        if next_url:
            return redirect(append_query_param(next_url, pet_id=pet.id))
        return redirect(url_for('pets.view', id=pet.id))

    return render_template('pets/form.html', form=form, title='Add New Pet', next_url=next_url)


@pets_bp.route('/quick-create', methods=['POST'])
@login_required
@staff_required
def quick_create():
    payload = request.get_json(silent=True) or {}
    errors = {}

    owner_id = payload.get('owner_id')
    owner_payload = payload.get('owner') or {}
    pet_payload = payload.get('pet') or payload

    owner = None
    owner_form = None
    if owner_id:
        owner = resolve_tenant_record(Owner, owner_id)
        if not owner:
            errors['owner_id'] = ['Selected owner was not found or access denied.']
    else:
        owner_data = {
            'first_name': (owner_payload.get('first_name') or '').strip(),
            'last_name': (owner_payload.get('last_name') or '').strip(),
            'phone': (owner_payload.get('phone') or '').strip(),
            'email': (owner_payload.get('email') or '').strip(),
        }
        owner_form = OwnerForm(meta={'csrf': False}, data=owner_data)
        if not owner_form.validate():
            for field, msgs in owner_form.errors.items():
                errors[f'owner.{field}'] = msgs
        else:
            confirm_dup = bool(payload.get('confirm_duplicate'))
            dups = find_duplicate_owners_by_phone(owner_form.phone.data)
            if dups and not confirm_dup:
                return jsonify({
                    'ok': False,
                    'errors': {'owner.phone': ['An owner with this phone number already exists.']},
                    'duplicates': [{'id': d.id, 'text': d.full_name, 'phone': d.phone} for d in dups],
                }), 409

    # Validate pet fields using PetForm rules
    species_choices = [(s.id, s.name) for s in Species.query_active().order_by(Species.name).all()]
    raw_species = pet_payload.get('species_id')
    raw_breed = pet_payload.get('breed_id')
    pet_data = {
        'name': (pet_payload.get('name') or '').strip(),
        'owner_id': int(owner_id) if owner_id else 1,  # placeholder for PetForm validator when creating new owner
        'species_id': int(raw_species) if raw_species not in (None, '', 0, '0') else None,
        'breed_id': int(raw_breed) if raw_breed not in (None, '', 0, '0') else None,
        'gender': pet_payload.get('gender') or 'Male',
        'status': 'Active',
    }
    pet_form = PetForm(meta={'csrf': False}, data=pet_data)
    pet_form.species_id.choices = species_choices
    if not pet_form.validate():
        for field, msgs in pet_form.errors.items():
            if field == 'owner_id' and not owner_id:
                continue
            errors[f'pet.{field}'] = msgs

    species = Species.query_active().filter_by(id=pet_data['species_id']).first() if pet_data['species_id'] else None
    if pet_data['species_id'] and not species:
        errors['pet.species_id'] = ['Selected species is invalid.']

    breed = None
    if pet_data['breed_id'] and species:
        breed = Breed.query_active().filter_by(id=pet_data['breed_id'], species_id=species.id).first()
        if not breed:
            errors['pet.breed_id'] = ['Selected breed does not match species.']

    if errors:
        return jsonify({'ok': False, 'errors': errors}), 400

    try:
        clinic = get_current_clinic()
        current_count = tenant_filter(Pet.query_active(), Pet).count()
        check_pet_quota(clinic, current_count)

        if owner is None:
            owner = Owner(
                clinic_id=get_current_tenant_id(),
                first_name=owner_form.first_name.data.strip(),
                last_name=owner_form.last_name.data.strip(),
                email=owner_form.email.data.strip().lower() if owner_form.email.data else None,
                phone=owner_form.phone.data.strip(),
                registered_by=current_user.id,
            )
            db.session.add(owner)
            db.session.flush()
            log_activity('CREATE', 'Owner', owner.id, f'Quick-registered owner {owner.full_name}')

        pet = Pet(
            name=pet_form.name.data.strip(),
            owner_id=owner.id,
            species_id=species.id,
            breed_id=breed.id if breed else None,
            gender=pet_form.gender.data or 'Male',
            status='Active',
        )
        db.session.add(pet)
        db.session.flush()
        log_activity('CREATE', 'Pet', pet.id, f'Quick-registered pet {pet.name} for Owner ID {owner.id}')
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return jsonify({
        'ok': True,
        'pet': {
            'id': pet.id,
            'text': f'{pet.name} ({species.name})',
            'sub': f'Owner: {owner.full_name} - {owner.phone}',
        },
        'owner': {
            'id': owner.id,
            'text': f'{owner.full_name} ({owner.phone})',
        },
    }), 201


@pets_bp.route('/<int:id>')
@login_required
def view(id):
    pet = Pet.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(pet)
    if current_user.has_role('User'):
        owner_profile = current_user.owner_profile
        if not owner_profile or pet.owner_id != owner_profile.id:
            abort(403)
    allergy_form = AllergyForm()

    medical_records = MedicalRecord.query_active().filter_by(pet_id=pet.id).order_by(MedicalRecord.visit_date.desc()).all()
    vaccinations = VaccinationRecord.query_active().filter_by(pet_id=pet.id).order_by(VaccinationRecord.administration_date.desc()).all()
    dewormings = [d for d in pet.deworming_records if not d.is_deleted]
    lab_orders = LabOrder.query_active().filter_by(pet_id=pet.id).order_by(LabOrder.order_date.desc()).all()
    appointments = [a for a in pet.appointments if not a.is_deleted]
    allergies = [a for a in pet.allergies if not a.is_deleted]
    other_pets = (
        Pet.query_active()
        .filter(Pet.owner_id == pet.owner_id, Pet.id != pet.id)
        .order_by(Pet.name.asc())
        .all()
    )
    owner_balance = (
        db.session.query(db.func.coalesce(db.func.sum(Invoice.total_amount - Invoice.paid_amount), 0))
        .filter(
            Invoice.owner_id == pet.owner_id,
            Invoice.deleted_at.is_(None),
            Invoice.status.in_(['Draft', 'Unpaid', 'Partially-Paid']),
        )
        .scalar()
    ) or 0

    return render_template(
        'pets/view.html',
        pet=pet,
        allergy_form=allergy_form,
        medical_records=medical_records,
        vaccinations=vaccinations,
        dewormings=dewormings,
        lab_orders=lab_orders,
        appointments=appointments,
        allergies=allergies,
        other_pets=other_pets,
        owner_balance=owner_balance,
    )


@pets_bp.route('/<int:id>/edit', methods=['GET', 'POST'])
@login_required
@staff_required
def edit(id):
    pet = Pet.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(pet)
    form = PetForm(obj=pet)
    next_url = get_safe_next_url()

    form.species_id.choices = [(s.id, s.name) for s in Species.query_active().order_by(Species.name).all()]
    hydrate_lookup_choice(form.owner_id, Owner, lambda o: f"{o.full_name} ({o.phone})", pet.owner_id)
    hydrate_lookup_choice(form.breed_id, Breed, lambda b: b.name, pet.breed_id)

    if form.validate_on_submit():
        owner = resolve_tenant_record(Owner, form.owner_id.data)
        if not owner:
            flash('Selected pet owner was not found or access denied.', 'danger')
            return render_template('pets/form.html', form=form, title=f'Edit Pet: {pet.name}', pet=pet), 403
        breed = resolve_tenant_record(Breed, form.breed_id.data) if form.breed_id.data else None
        pet.name = form.name.data.strip()
        pet.owner_id = owner.id
        pet.species_id = form.species_id.data
        pet.breed_id = breed.id if breed else None
        pet.gender = form.gender.data
        pet.status = form.status.data or 'Active'
        pet.date_of_birth = form.date_of_birth.data
        pet.color = form.color.data.strip() if form.color.data else None
        pet.weight = form.weight.data
        pet.microchip_number = form.microchip_number.data.strip() if form.microchip_number.data else None
        pet.is_neutered = form.is_neutered.data
        pet.insurance_number = form.insurance_number.data.strip() if form.insurance_number.data else None
        pet.notes = form.notes.data

        if form.photo.data:
            from pathlib import Path
            upload_dir = Path(current_app.root_path) / 'static' / 'uploads' / 'pets'
            saved_photo = validate_and_save_upload(form.photo.data, upload_dir)
            pet.photo_filename = saved_photo

        log_activity('UPDATE', 'Pet', pet.id, f'Updated pet profile: {pet.name}')
        db.session.commit()
        flash(f'Pet "{pet.name}" details updated successfully.', 'success')
        if next_url:
            return redirect(append_query_param(next_url, pet_id=pet.id))
        return redirect(url_for('pets.view', id=pet.id))

    return render_template('pets/form.html', form=form, title=f'Edit Pet: {pet.name}', pet=pet, next_url=next_url)


@pets_bp.route('/<int:id>/delete', methods=['POST'])
@login_required
@staff_required
def delete(id):
    pet = Pet.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(pet)
    pet.soft_delete(user_id=current_user.id)
    log_activity('DELETE', 'Pet', pet.id, f'Soft-deleted pet {pet.name}')
    db.session.commit()

    flash(f'Pet "{pet.name}" moved to Recycle Bin. You can restore it anytime.', 'warning')
    return redirect(url_for('pets.index'))


@pets_bp.route('/<int:id>/allergies/add', methods=['POST'])
@login_required
@staff_required
def add_allergy(id):
    pet = Pet.query_active().filter_by(id=id).first_or_404()
    form = AllergyForm()
    if form.validate_on_submit():
        allergy = Allergy(
            pet_id=pet.id,
            allergen=form.allergen.data.strip(),
            severity=form.severity.data,
            reaction=form.reaction.data,
            diagnosed_date=form.diagnosed_date.data,
            notes=form.notes.data
        )
        db.session.add(allergy)
        log_activity('CREATE', 'Allergy', pet.id, f'Added allergy {allergy.allergen} to pet {pet.name}')
        db.session.commit()
        flash(f'Allergy "{allergy.allergen}" recorded for {pet.name}.', 'success')
    return redirect(url_for('pets.view', id=pet.id))


@pets_bp.route('/api/breeds/<int:species_id>')
@login_required
def get_breeds_by_species(species_id):
    breeds = Breed.query_active().filter_by(species_id=species_id).order_by(Breed.name).all()
    return jsonify([{'id': b.id, 'name': b.name} for b in breeds])


@pets_bp.route('/<int:id>/photo', methods=['POST'])
@login_required
@staff_required
def upload_photo(id):
    pet = Pet.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(pet)

    if 'photo' not in request.files:
        abort(400, description="No file uploaded.")

    file = request.files['photo']
    upload_dir = os.path.join(current_app.root_path, 'static', 'uploads', 'pets')
    filename = validate_and_save_upload(file, upload_dir)

    pet.photo_filename = filename
    log_activity('UPDATE', 'Pet', pet.id, f"Uploaded new photo for pet {pet.name}")
    db.session.commit()

    flash(f"Photo updated for {pet.name}!", "success")
    return redirect(url_for('pets.view', id=pet.id))



def _health_card_serializer():
    from itsdangerous import URLSafeTimedSerializer
    return URLSafeTimedSerializer(current_app.config['SECRET_KEY'],
                                  salt='pet-health-card')


@pets_bp.route('/<int:id>/health-card-link')
@login_required
def health_card_link(id):
    """Owner/staff generates a 30-day share link for the pet health card
    (e.g. send on WhatsApp to another clinic/groomer)."""
    pet = Pet.query_active().filter_by(id=id).first_or_404()
    assert_tenant_access(pet)
    if current_user.has_role('User'):
        owner_profile = current_user.owner_profile
        if not owner_profile or pet.owner_id != owner_profile.id:
            abort(403)
    token = _health_card_serializer().dumps({'pet_id': pet.id})
    share_url = url_for('pets.health_card', token=token, _external=True)
    flash(f'Health card share link (30 din valid): {share_url}', 'success')
    return redirect(url_for('pets.view', id=pet.id))


@pets_bp.route('/health-card/<token>')
def health_card(token):
    """Public read-only pet health card via signed expiring link.
    Shows pet basics + vaccination history only — no owner phone,
    address, invoices or medical notes."""
    from itsdangerous import BadSignature, SignatureExpired
    try:
        data = _health_card_serializer().loads(token, max_age=30 * 24 * 3600)
    except (BadSignature, SignatureExpired):
        abort(404)
    pet = Pet.query_active().filter_by(id=data.get('pet_id')).first()
    if pet is None:
        abort(404)
    vaccinations = (VaccinationRecord.query_active().filter_by(pet_id=pet.id)
                    .order_by(VaccinationRecord.administration_date.desc()).all())
    dewormings = [d for d in pet.deworming_records if not d.is_deleted]
    return render_template('pets/health_card.html', pet=pet,
                           vaccinations=vaccinations, dewormings=dewormings)
