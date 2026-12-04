from flask import Blueprint, abort, jsonify, request
from flask_login import login_required
from sqlalchemy import case, func, or_
from sqlalchemy.orm import joinedload

from app.extensions import limiter
from app.models import (
    AppointmentType,
    Breed,
    Clinic,
    ClinicService,
    Diagnosis,
    LabTest,
    Medicine,
    Owner,
    PaymentMethod,
    Pet,
    Room,
    Species,
    User,
    VaccineCatalog,
)
from app.utils.tenant import is_pet_owner_only, tenant_filter

lookup_bp = Blueprint('lookup', __name__, url_prefix='/lookup')

PAGE_SIZE = 20
MAX_Q_LEN = 80


def _parse_ids(raw_ids: str) -> list[int]:
    ids = []
    for part in (raw_ids or '').split(','):
        part = part.strip()
        if part.isdigit():
            ids.append(int(part))
    return ids[:50]


def _paginate_query(query, page: int):
    rows = query.offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE + 1).all()
    has_more = len(rows) > PAGE_SIZE
    return rows[:PAGE_SIZE], has_more


@lookup_bp.route('/<kind>')
@login_required
@limiter.limit('120 per minute')
def search(kind: str):
    q = (request.args.get('q') or '').strip()[:MAX_Q_LEN]
    page = max(1, request.args.get('page', 1, type=int) or 1)
    ids = _parse_ids(request.args.get('ids', ''))

    like = f'%{q}%'
    prefix = f'{q}%'

    if kind == 'pet':
        query = tenant_filter(Pet.query_active(), Pet).options(
            joinedload(Pet.owner),
            joinedload(Pet.species),
        )
        if is_pet_owner_only():
            from flask_login import current_user
            owner = getattr(current_user, 'owner_profile', None)
            query = query.filter(Pet.owner_id == (owner.id if owner else -1))
        if ids:
            rows = query.filter(Pet.id.in_(ids)).order_by(Pet.name.asc()).all()
            has_more = False
        else:
            if q:
                query = query.filter(
                    or_(
                        Pet.name.ilike(like),
                        Pet.microchip_number.ilike(like),
                        Pet.owner.has(
                            or_(
                                Owner.first_name.ilike(like),
                                Owner.last_name.ilike(like),
                                Owner.phone.ilike(like),
                                (Owner.first_name + ' ' + Owner.last_name).ilike(like),
                            )
                        ),
                    )
                )
                rank = case((Pet.name.ilike(prefix), 0), else_=1)
                query = query.order_by(rank, Pet.name.asc())
            else:
                query = query.order_by(Pet.name.asc())
            rows, has_more = _paginate_query(query, page)

        results = [
            {
                'id': p.id,
                'text': f'{p.name} ({p.species.name})' if p.species else p.name,
                'sub': f'Owner: {p.owner.full_name} - {p.owner.phone}' if p.owner else '',
            }
            for p in rows
        ]
        return jsonify({'results': results, 'has_more': has_more})

    if kind == 'owner':
        query = tenant_filter(Owner.query_active(), Owner)
        if is_pet_owner_only():
            from flask_login import current_user
            owner = getattr(current_user, 'owner_profile', None)
            query = query.filter(Owner.id == (owner.id if owner else -1))
        if ids:
            rows = query.filter(Owner.id.in_(ids)).order_by(Owner.first_name.asc(), Owner.last_name.asc()).all()
            has_more = False
        else:
            if q:
                full_name = Owner.first_name + ' ' + Owner.last_name
                query = query.filter(
                    or_(
                        Owner.first_name.ilike(like),
                        Owner.last_name.ilike(like),
                        Owner.phone.ilike(like),
                        Owner.email.ilike(like),
                        full_name.ilike(like),
                    )
                )
                rank = case(
                    (or_(Owner.first_name.ilike(prefix), Owner.last_name.ilike(prefix)), 0),
                    else_=1,
                )
                query = query.order_by(rank, Owner.first_name.asc(), Owner.last_name.asc())
            else:
                query = query.order_by(Owner.first_name.asc(), Owner.last_name.asc())
            rows, has_more = _paginate_query(query, page)

        results = [
            {
                'id': o.id,
                'text': o.full_name,
                'sub': f'{o.phone}' + (f' • {o.email}' if o.email else ''),
            }
            for o in rows
        ]
        return jsonify({'results': results, 'has_more': has_more})

    if kind == 'medicine':
        query = tenant_filter(Medicine.query_active(), Medicine)
        if ids:
            rows = query.filter(Medicine.id.in_(ids)).order_by(Medicine.name.asc()).all()
            has_more = False
        else:
            if q:
                query = query.filter(
                    or_(
                        Medicine.name.ilike(like),
                        Medicine.generic_name.ilike(like),
                        Medicine.strength.ilike(like),
                    )
                )
                rank = case((Medicine.name.ilike(prefix), 0), else_=1)
                query = query.order_by(rank, Medicine.name.asc())
            else:
                query = query.order_by(Medicine.name.asc())
            rows, has_more = _paginate_query(query, page)

        results = [
            {
                'id': m.id,
                'text': m.name,
                'sub': f'{m.strength or m.unit or "Unit"} • PKR {float(m.base_price or 0):.2f}',
            }
            for m in rows
        ]
        return jsonify({'results': results, 'has_more': has_more})

    if kind == 'diagnosis':
        query = tenant_filter(Diagnosis.query_active(), Diagnosis)
        if ids:
            rows = query.filter(Diagnosis.id.in_(ids)).order_by(Diagnosis.name.asc()).all()
            has_more = False
        else:
            if q:
                query = query.filter(
                    or_(
                        Diagnosis.name.ilike(like),
                        Diagnosis.code.ilike(like),
                        Diagnosis.category.ilike(like),
                    )
                )
                rank = case((or_(Diagnosis.name.ilike(prefix), Diagnosis.code.ilike(prefix)), 0), else_=1)
                query = query.order_by(rank, Diagnosis.name.asc())
            else:
                query = query.order_by(Diagnosis.name.asc())
            rows, has_more = _paginate_query(query, page)

        results = [
            {
                'id': d.id,
                'text': d.name,
                'sub': f'{d.code or "No code"}' + (f' • {d.category}' if d.category else ''),
            }
            for d in rows
        ]
        return jsonify({'results': results, 'has_more': has_more})

    if kind == 'vaccine':
        query = tenant_filter(VaccineCatalog.query_active(), VaccineCatalog)
        if ids:
            rows = query.filter(VaccineCatalog.id.in_(ids)).order_by(VaccineCatalog.name.asc()).all()
            has_more = False
        else:
            if q:
                query = query.filter(
                    or_(
                        VaccineCatalog.name.ilike(like),
                        VaccineCatalog.manufacturer.ilike(like),
                    )
                )
                rank = case((VaccineCatalog.name.ilike(prefix), 0), else_=1)
                query = query.order_by(rank, VaccineCatalog.name.asc())
            else:
                query = query.order_by(VaccineCatalog.name.asc())
            rows, has_more = _paginate_query(query, page)

        results = [
            {
                'id': v.id,
                'text': v.name,
                'sub': v.manufacturer or 'General',
            }
            for v in rows
        ]
        return jsonify({'results': results, 'has_more': has_more})

    if kind == 'lab_test':
        query = tenant_filter(LabTest.query_active(), LabTest)
        if ids:
            rows = query.filter(LabTest.id.in_(ids)).order_by(LabTest.name.asc()).all()
            has_more = False
        else:
            if q:
                query = query.filter(
                    or_(
                        LabTest.name.ilike(like),
                        LabTest.code.ilike(like),
                        LabTest.category.ilike(like),
                    )
                )
                rank = case((LabTest.name.ilike(prefix), 0), else_=1)
                query = query.order_by(rank, LabTest.name.asc())
            else:
                query = query.order_by(LabTest.name.asc())
            rows, has_more = _paginate_query(query, page)

        results = [
            {
                'id': t.id,
                'text': t.name,
                'sub': f'{t.category or "Lab"}' + (f' • {t.sample_type}' if t.sample_type else ''),
            }
            for t in rows
        ]
        return jsonify({'results': results, 'has_more': has_more})

    # Small kinds (preloaded / client-side search, also available via endpoint)
    if kind == 'doctor':
        from app.utils.staff import format_doctor_label, get_doctors
        doctors = get_doctors()
        if ids:
            id_set = set(ids)
            doctors = [d for d in doctors if d.id in id_set]
        if q:
            ql = q.lower()
            doctors = [
                d for d in doctors
                if ql in format_doctor_label(d).lower()
            ]
        results = [
            {
                'id': d.id,
                'text': format_doctor_label(d),
                'sub': d.staff_profile.specialization if d.staff_profile and d.staff_profile.specialization else '',
            }
            for d in doctors[:PAGE_SIZE]
        ]
        return jsonify({'results': results, 'has_more': len(doctors) > PAGE_SIZE})

    if kind == 'clinic':
        query = Clinic.query_active().filter(Clinic.is_active.is_(True))
        if ids:
            query = query.filter(Clinic.id.in_(ids))
        elif q:
            query = query.filter(Clinic.name.ilike(like))
        rows = query.order_by(Clinic.name.asc()).all()
        results = [{'id': c.id, 'text': c.name, 'sub': c.city or ''} for c in rows]
        return jsonify({'results': results, 'has_more': False})

    if kind == 'appointment_type':
        query = tenant_filter(AppointmentType.query_active(), AppointmentType)
        if ids:
            query = query.filter(AppointmentType.id.in_(ids))
        elif q:
            query = query.filter(AppointmentType.name.ilike(like))
        rows = query.order_by(AppointmentType.name.asc()).all()
        results = [
            {
                'id': a.id,
                'text': a.name,
                'sub': f'{a.duration_minutes or 30} min • PKR {float(a.base_fee or 0):.2f}',
            }
            for a in rows
        ]
        return jsonify({'results': results, 'has_more': False})

    if kind == 'species':
        query = Species.query_active()
        if ids:
            query = query.filter(Species.id.in_(ids))
        elif q:
            query = query.filter(Species.name.ilike(like))
        rows = query.order_by(Species.name.asc()).all()
        results = [{'id': s.id, 'text': s.name, 'sub': ''} for s in rows]
        return jsonify({'results': results, 'has_more': False})

    if kind == 'breed':
        species_id = request.args.get('species_id', type=int)
        query = Breed.query_active()
        if species_id:
            query = query.filter(Breed.species_id == species_id)
        if ids:
            query = query.filter(Breed.id.in_(ids))
        elif q:
            query = query.filter(Breed.name.ilike(like))
        rows = query.order_by(Breed.name.asc()).all()
        results = [{'id': b.id, 'text': b.name, 'sub': ''} for b in rows]
        return jsonify({'results': results, 'has_more': False})

    if kind == 'payment_method':
        query = tenant_filter(PaymentMethod.query.filter(PaymentMethod.is_active.is_(True)), PaymentMethod)
        if ids:
            query = query.filter(PaymentMethod.id.in_(ids))
        elif q:
            query = query.filter(PaymentMethod.name.ilike(like))
        rows = query.order_by(PaymentMethod.name.asc()).all()
        results = [{'id': pm.id, 'text': pm.name, 'sub': pm.description or ''} for pm in rows]
        return jsonify({'results': results, 'has_more': False})

    if kind == 'room':
        query = tenant_filter(Room.query_active(), Room)
        if ids:
            query = query.filter(Room.id.in_(ids))
        elif q:
            query = query.filter(or_(Room.room_number.ilike(like), Room.room_type.ilike(like)))
        rows = query.order_by(Room.room_number.asc()).all()
        results = [{'id': r.id, 'text': r.room_number, 'sub': r.room_type or ''} for r in rows]
        return jsonify({'results': results, 'has_more': False})

    if kind == 'billable_item':
        results = []
        svc_q = tenant_filter(ClinicService.query_active(), ClinicService).filter(ClinicService.is_active.is_(True))
        med_q = tenant_filter(Medicine.query_active(), Medicine)
        lab_q = tenant_filter(LabTest.query_active(), LabTest)
        if q:
            svc_q = svc_q.filter(or_(ClinicService.name.ilike(like), ClinicService.category.ilike(like)))
            med_q = med_q.filter(or_(Medicine.name.ilike(like), Medicine.generic_name.ilike(like)))
            lab_q = lab_q.filter(or_(LabTest.name.ilike(like), LabTest.code.ilike(like)))

        for s in svc_q.order_by(ClinicService.name.asc()).limit(8).all():
            results.append({
                'id': f'service:{s.id}',
                'text': s.name,
                'sub': f'{s.category} • PKR {float(s.price or 0):.2f}',
                'name': s.name,
                'category': s.category or 'Consultation',
                'price': f'{float(s.price or 0):.2f}',
            })
        for m in med_q.order_by(Medicine.name.asc()).limit(6).all():
            results.append({
                'id': f'medicine:{m.id}',
                'text': m.name,
                'sub': f'Pharmacy • PKR {float(m.base_price or 0):.2f}',
                'name': m.name,
                'category': 'Pharmacy',
                'price': f'{float(m.base_price or 0):.2f}',
            })
        for t in lab_q.order_by(LabTest.name.asc()).limit(6).all():
            results.append({
                'id': f'lab_test:{t.id}',
                'text': t.name,
                'sub': f'Laboratory • PKR {float(t.base_price or 0):.2f}',
                'name': t.name,
                'category': 'Laboratory',
                'price': f'{float(t.base_price or 0):.2f}',
            })
        return jsonify({'results': results[:PAGE_SIZE], 'has_more': False})

    abort(404)
