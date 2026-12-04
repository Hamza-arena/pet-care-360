from datetime import date, datetime, time, timedelta

from app.extensions import db
from app.models.appointments import Appointment, AppointmentRescheduleRequest, AppointmentType, PatientNotification
from app.models.auth import User
from app.services.notifications import get_notification_service
from app.utils.appointments import check_doctor_schedule_status, get_doctor_day_slots
from app.utils.staff import get_doctors


def _doctor_matches_service(doctor: User, required_spec: str | None) -> bool:
    """Verify doctor eligibility against AppointmentType.required_specialization when configured."""
    if not required_spec or not required_spec.strip():
        return True
    req = required_spec.strip().lower()
    doc_spec = (
        doctor.staff_profile.specialization.strip().lower()
        if doctor.staff_profile and doctor.staff_profile.specialization
        else ''
    )
    return req in doc_spec or doc_spec == req


def get_unavailability_alternatives(
    clinic_id: int,
    doctor_id: int,
    target_date: date,
    appointment_type_id: int | None = None,
    target_time: time | None = None,
    duration_minutes: int = 30,
    exclude_appointment_id: int | None = None,
    lookahead_days: int = 14,
) -> dict:
    """Compute Option A (alternative doctors), Option B (next dates), and Option C (same-day times)."""
    orig_doc = db.session.get(User, doctor_id) if doctor_id else None
    apt_type = db.session.get(AppointmentType, appointment_type_id) if appointment_type_id else None
    dur = int(duration_minutes or (apt_type.duration_minutes if apt_type and apt_type.duration_minutes else 30))
    req_spec = getattr(apt_type, 'required_specialization', None) if apt_type else None

    warn_msg, _ = check_doctor_schedule_status(clinic_id, orig_doc, target_date, target_time, dur) if orig_doc else (None, False)

    # Option C: Same doctor, same date, other available times
    same_day_all = get_doctor_day_slots(
        clinic_id,
        doctor_id,
        target_date,
        duration_minutes=dur,
        exclude_appointment_id=exclude_appointment_id,
    ) if doctor_id else []
    target_time_str = target_time.strftime('%H:%M') if target_time else None
    same_day_slots = [
        s['time'] for s in same_day_all
        if s['available'] and s['time'] != target_time_str
    ]

    # Option A: Alternative eligible doctors available on target_date
    orig_spec = (
        orig_doc.staff_profile.specialization.strip().lower()
        if orig_doc and orig_doc.staff_profile and orig_doc.staff_profile.specialization
        else ''
    )

    alt_doctors = []
    for doc in get_doctors(clinic_id):
        if doc.id == doctor_id:
            continue
        if not _doctor_matches_service(doc, req_spec):
            continue
        doc_slots = [
            s['time']
            for s in get_doctor_day_slots(
                clinic_id,
                doc.id,
                target_date,
                duration_minutes=dur,
                exclude_appointment_id=exclude_appointment_id,
            )
            if s['available']
        ]
        if not doc_slots:
            continue

        prof = doc.staff_profile
        doc_spec = prof.specialization.strip() if prof and prof.specialization else None
        spec_match = 0 if (orig_spec and doc_spec and doc_spec.lower() == orig_spec) else 1

        if target_time_str:
            target_mins = target_time.hour * 60 + target_time.minute
            closest_diff = min(
                abs((int(t[:2]) * 60 + int(t[3:])) - target_mins)
                for t in doc_slots
            )
        else:
            closest_diff = 0

        alt_doctors.append({
            'id': doc.id,
            'name': f"Dr. {doc.first_name or ''} {doc.last_name or ''}".strip() or doc.username,
            'specialization': doc_spec,
            'qualification': prof.qualification if prof and prof.qualification else None,
            'photo_filename': prof.photo_filename if prof and prof.photo_filename else None,
            'slots': doc_slots,
            '_sort_key': (spec_match, closest_diff, -len(doc_slots)),
        })

    alt_doctors.sort(key=lambda d: d['_sort_key'])
    for d in alt_doctors:
        d.pop('_sort_key', None)

    # Option B: Original doctor's next available dates (lookahead up to 14 days)
    next_dates = []
    if doctor_id:
        start_scan = max(date.today(), target_date + timedelta(days=1))
        for offset in range(lookahead_days):
            cand_date = start_scan + timedelta(days=offset)
            day_slots = [
                s['time']
                for s in get_doctor_day_slots(
                    clinic_id,
                    doctor_id,
                    cand_date,
                    duration_minutes=dur,
                    exclude_appointment_id=exclude_appointment_id,
                )
                if s['available']
            ]
            if day_slots:
                next_dates.append({
                    'date': cand_date.isoformat(),
                    'label': cand_date.strftime('%a, %b %d, %Y'),
                    'slots': day_slots,
                })
                if len(next_dates) >= 4:
                    break

    return {
        'unavailable_reason': warn_msg,
        'doctor_name': f"Dr. {orig_doc.first_name} {orig_doc.last_name}".strip() if orig_doc else '',
        'date_label': target_date.strftime('%b %d, %Y'),
        'same_day_slots': same_day_slots,
        'alternative_doctors': alt_doctors,
        'next_available_dates': next_dates,
    }


def notify_affected_appointments_for_reschedule(
    appointments: list[Appointment],
    reason_text: str,
    exception_id: int | None = None,
) -> int:
    """Create AppointmentRescheduleRequest + In-App & Email PatientNotifications without cancelling."""
    notif_service = get_notification_service()
    created_count = 0

    for apt in appointments:
        apt.needs_reassignment = True

        existing_req = (
            AppointmentRescheduleRequest.query
            .filter_by(appointment_id=apt.id, status='Pending_Patient')
            .first()
        )
        if not existing_req:
            req = AppointmentRescheduleRequest(
                clinic_id=apt.clinic_id,
                appointment_id=apt.id,
                exception_id=exception_id,
                reason=reason_text[:255],
                status='Pending_Patient',
            )
            db.session.add(req)

        owner = apt.pet.owner if apt.pet else None
        owner_user = None
        if owner and owner.email:
            owner_user = User.query.filter_by(email=owner.email, deleted_at=None).first()

        doc_name = f"Dr. {apt.doctor.first_name} {apt.doctor.last_name}" if apt.doctor else "your doctor"
        pet_name = apt.pet.name if apt.pet else "your pet"
        date_str = apt.appointment_date.strftime('%b %d, %Y')
        time_str = apt.appointment_time.strftime('%I:%M %p')
        title = f"Reschedule Needed: {pet_name}'s Appointment on {date_str}"
        body = (
            f"Your appointment for {pet_name} with {doc_name} on {date_str} at {time_str} "
            f"requires rescheduling ({reason_text}). Please choose an alternative doctor or a new date in your portal."
        )

        # In-app notification
        db.session.add(PatientNotification(
            clinic_id=apt.clinic_id,
            user_id=owner_user.id if owner_user else None,
            owner_id=owner.id if owner else None,
            appointment_id=apt.id,
            title=title,
            message=body,
            channel='in_app',
            status='sent',
        ))

        # Email notification with delivery status tracking
        if owner and owner.email:
            email_notif = PatientNotification(
                clinic_id=apt.clinic_id,
                user_id=owner_user.id if owner_user else None,
                owner_id=owner.id,
                appointment_id=apt.id,
                title=title,
                message=body,
                channel='email',
                status='pending',
            )
            db.session.add(email_notif)
            try:
                ok = notif_service.send_email(owner.email, title, body)
                email_notif.status = 'sent' if ok else 'failed'
                if not ok:
                    email_notif.error_message = 'Email provider returned False'
            except Exception as exc:  # noqa: BLE001
                email_notif.status = 'failed'
                email_notif.error_message = str(exc)[:250]

        created_count += 1

    return created_count


def cancel_appointment_record(
    appointment: Appointment,
    actor_user: User,
    reason: str | None = None,
    bypass_policy: bool = False,
) -> tuple[bool, str, str | None]:
    """Atomically cancel an appointment, release its slot, update charges/history, and notify patient & doctor.

    Returns (success, message, billing_warning_or_none).
    """
    from datetime import UTC
    from app.models.appointments import AppointmentStatusHistory
    from app.models.audit import log_activity
    from app.models.clinic import Clinic
    from app.models.finance import Charge
    from app.services.charges import cancel_pending_charge

    if db.engine.dialect.name == 'postgresql':
        db.session.query(Appointment.id).filter(Appointment.id == appointment.id).with_for_update().first()
        db.session.refresh(appointment)

    if appointment.status in ('Cancelled', 'No-Show'):
        return False, 'This appointment is already cancelled.', None

    if appointment.status in ('Completed', 'In-Consultation'):
        return False, 'Completed or in-progress appointments cannot be cancelled.', None

    clinic = db.session.get(Clinic, appointment.clinic_id)
    now_local = datetime.now()
    apt_dt = datetime.combine(appointment.appointment_date, appointment.appointment_time)

    if not bypass_policy:
        if apt_dt < now_local:
            return False, 'Past appointments cannot be cancelled online.', None
        notice_hrs = int(getattr(clinic, 'cancellation_notice_hours', 0) or 0)
        if notice_hrs > 0 and (apt_dt - now_local) < timedelta(hours=notice_hrs):
            phone_txt = f' Please call {clinic.phone} for assistance.' if clinic and clinic.phone else ''
            return (
                False,
                f'Clinic policy requires at least {notice_hrs} hour(s) notice before the appointment.{phone_txt}',
                None,
            )

    old_stat = appointment.status
    clean_reason = (reason or '').strip()[:255] or None

    appointment.status = 'Cancelled'
    appointment.cancelled_at = datetime.now(UTC)
    appointment.cancelled_by = actor_user.id
    appointment.cancellation_reason = clean_reason
    appointment.needs_reassignment = False

    if appointment.queue_token:
        appointment.queue_token.status = 'Cancelled'

    # Resolve any open reschedule requests
    open_reqs = (
        AppointmentRescheduleRequest.query
        .filter_by(appointment_id=appointment.id)
        .filter(AppointmentRescheduleRequest.status.in_(['Pending_Patient', 'Declined']))
        .all()
    )
    for req in open_reqs:
        req.status = 'Resolved_By_Staff'
        req.resolved_by = actor_user.id
        req.resolved_at = datetime.now(UTC)

    cancel_pending_charge('Appointment', appointment.id, clinic_id=appointment.clinic_id)
    billed_charge = Charge.query.filter_by(
        clinic_id=appointment.clinic_id,
        reference_type='Appointment',
        reference_id=appointment.id,
        status='Billed',
    ).first()
    billing_warn = (
        'Associated consultation charge is already billed; review invoice for credit note or refund if applicable.'
        if billed_charge
        else None
    )

    history_note = clean_reason or f'Cancelled by {actor_user.username}'
    db.session.add(AppointmentStatusHistory(
        appointment_id=appointment.id,
        old_status=old_stat,
        new_status='Cancelled',
        changed_by=actor_user.id,
        notes=history_note,
    ))
    log_activity(
        'CANCEL',
        'Appointment',
        appointment.id,
        f'Cancelled appointment #{appointment.id} ({old_stat} -> Cancelled)'
        + (f' | Reason: {clean_reason}' if clean_reason else ''),
    )

    # Dispatch notifications (never roll back cancellation on email failure)
    doc_name = f"Dr. {appointment.doctor.first_name} {appointment.doctor.last_name}" if appointment.doctor else 'your doctor'
    pet_name = appointment.pet.name if appointment.pet else 'your pet'
    date_str = appointment.appointment_date.strftime('%B %d, %Y')
    time_str = appointment.appointment_time.strftime('%I:%M %p')
    owner = appointment.pet.owner if appointment.pet else None
    owner_user = User.query.filter_by(email=owner.email, deleted_at=None).first() if owner and owner.email else None

    patient_title = f'Appointment Cancelled: {pet_name} on {date_str}'
    patient_msg = f'Your appointment with {doc_name} scheduled for {date_str} at {time_str} has been successfully cancelled.'

    db.session.add(PatientNotification(
        clinic_id=appointment.clinic_id,
        user_id=owner_user.id if owner_user else None,
        owner_id=owner.id if owner else None,
        appointment_id=appointment.id,
        title=patient_title,
        message=patient_msg,
        channel='in_app',
        status='sent',
    ))

    if owner and owner.email:
        email_notif = PatientNotification(
            clinic_id=appointment.clinic_id,
            user_id=owner_user.id if owner_user else None,
            owner_id=owner.id,
            appointment_id=appointment.id,
            title=patient_title,
            message=patient_msg,
            channel='email',
            status='pending',
        )
        db.session.add(email_notif)
        try:
            ok = get_notification_service().send_email(owner.email, patient_title, patient_msg)
            email_notif.status = 'sent' if ok else 'failed'
            if not ok:
                email_notif.error_message = 'Email provider returned False'
        except Exception as exc:  # noqa: BLE001
            email_notif.status = 'failed'
            email_notif.error_message = str(exc)[:250]

    # Notify assigned doctor in-app
    if appointment.doctor_id:
        owner_label = owner.full_name if owner else 'Pet Owner'
        doc_msg = (
            f'Appointment #{appointment.id} for {pet_name} ({owner_label}) on {date_str} at {time_str} '
            f'was cancelled by {actor_user.first_name or actor_user.username}.'
            + (f' Reason: {clean_reason}' if clean_reason else '')
        )
        db.session.add(PatientNotification(
            clinic_id=appointment.clinic_id,
            user_id=appointment.doctor_id,
            owner_id=None,
            appointment_id=appointment.id,
            title=f'Appointment Cancelled: {pet_name} ({time_str})',
            message=doc_msg,
            channel='in_app',
            status='sent',
        ))

    return True, patient_msg, billing_warn
