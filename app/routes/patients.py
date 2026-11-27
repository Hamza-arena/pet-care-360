import re
from collections import defaultdict

from flask import Blueprint, jsonify, render_template, request, url_for
from flask_login import login_required
from sqlalchemy import func, or_
from sqlalchemy.orm import joinedload

from app.extensions import limiter
from app.models import Owner, Pet, Species
from app.utils.decorators import staff_required
from app.utils.tenant import tenant_filter

patients_bp = Blueprint('patients', __name__, url_prefix='/patients')

PER_PAGE = 12
MAX_Q_LEN = 80


def _phone_variants(raw_q: str) -> list[str]:
    digits = re.sub(r'\D', '', raw_q or '')
    if len(digits) < 3:
        return []
    variants = {digits}
    if digits.startswith('92') and len(digits) > 4:
        core = digits[2:]
        variants.add(core)
        variants.add('0' + core)
    elif digits.startswith('0') and len(digits) > 3:
        core = digits[1:]
        variants.add(core)
        variants.add('92' + core)
    return list(variants)


def _clean_phone_sql():
    col = Owner.phone
    for ch in (' ', '-', '(', ')', '+'):
        col = func.replace(col, ch, '')
    return col


def _pet_matches_query(pet: Pet, q_lower: str, species_id: int | None) -> bool:
    if species_id and pet.species_id != species_id:
        return False
    if not q_lower:
        return False
    if q_lower in (pet.name or '').lower():
        return True
    if pet.microchip_number and q_lower in pet.microchip_number.lower():
        return True
    return False


def build_patients_query(q: str, filter_mode: str = 'all', species_id: int | None = None):
    query = tenant_filter(Owner.query_active(), Owner)

    if species_id:
        query = query.filter(
            Owner.pets.any(
                (Pet.deleted_at.is_(None)) & (Pet.species_id == species_id)
            )
        )

    if filter_mode == 'pets':
        query = query.filter(Owner.pets.any(Pet.deleted_at.is_(None)))

    if q:
        like = f'%{q}%'
        full_name = Owner.first_name + ' ' + Owner.last_name
        owner_preds = [
            Owner.first_name.ilike(like),
            Owner.last_name.ilike(like),
            full_name.ilike(like),
            Owner.email.ilike(like),
            Owner.phone.ilike(like),
        ]
        clean_phone = _clean_phone_sql()
        for variant in _phone_variants(q):
            owner_preds.append(clean_phone.ilike(f'%{variant}%'))

        pet_pred = Owner.pets.any(
            (Pet.deleted_at.is_(None))
            & or_(
                Pet.name.ilike(like),
                Pet.microchip_number.ilike(like),
            )
        )

        if filter_mode == 'owners':
            query = query.filter(or_(*owner_preds))
        else:
            query = query.filter(or_(*owner_preds, pet_pred))

    return query.order_by(Owner.created_at.desc(), Owner.id.desc())


def _load_pets_by_owner(owners, species_id: int | None = None) -> dict[int, list[Pet]]:
    owner_ids = [o.id for o in owners]
    grouped: dict[int, list[Pet]] = defaultdict(list)
    if not owner_ids:
        return grouped
    pet_q = (
        Pet.query_active()
        .options(joinedload(Pet.species), joinedload(Pet.breed))
        .filter(Pet.owner_id.in_(owner_ids))
    )
    if species_id:
        pet_q = pet_q.filter(Pet.species_id == species_id)
    for pet in pet_q.order_by(Pet.name.asc()).all():
        grouped[pet.owner_id].append(pet)
    return grouped


@patients_bp.route('/')
@login_required
@staff_required
def index():
    q = (request.args.get('q') or '').strip()[:MAX_Q_LEN]
    filter_mode = request.args.get('filter', 'all')
    if filter_mode not in ('all', 'pets', 'owners'):
        filter_mode = 'all'
    species_id = request.args.get('species_id', type=int)
    page = max(1, request.args.get('page', 1, type=int) or 1)

    query = build_patients_query(q, filter_mode=filter_mode, species_id=species_id)
    pagination = query.paginate(page=page, per_page=PER_PAGE, error_out=False)
    pets_by_owner = _load_pets_by_owner(pagination.items, species_id=species_id)

    q_lower = q.lower()
    cards = []
    for owner in pagination.items:
        active_pets = pets_by_owner.get(owner.id, [])
        matched_ids = {p.id for p in active_pets if _pet_matches_query(p, q_lower, species_id)}
        cards.append({
            'owner': owner,
            'pets': active_pets,
            'matched_pet_ids': matched_ids,
        })

    species_list = Species.query_active().order_by(Species.name.asc()).all()
    return render_template(
        'patients/index.html',
        pagination=pagination,
        cards=cards,
        search_q=q,
        filter_mode=filter_mode,
        species_list=species_list,
        selected_species=species_id,
    )


@patients_bp.route('/search.json')
@login_required
@staff_required
@limiter.limit('120 per minute')
def search_json():
    q = (request.args.get('q') or '').strip()[:MAX_Q_LEN]
    owners = build_patients_query(q, filter_mode='all').limit(8).all()
    pets_by_owner = _load_pets_by_owner(owners)
    q_lower = q.lower()
    results = []
    for owner in owners:
        active_pets = pets_by_owner.get(owner.id, [])
        results.append({
            'owner_id': owner.id,
            'owner_name': owner.full_name,
            'phone': owner.phone,
            'owner_url': url_for('owners.view', id=owner.id),
            'pets': [
                {
                    'id': p.id,
                    'name': p.name,
                    'species': p.species.name if p.species else '',
                    'url': url_for('pets.view', id=p.id),
                    'matched': _pet_matches_query(p, q_lower, None),
                }
                for p in active_pets
            ],
        })
    return jsonify({'results': results})
