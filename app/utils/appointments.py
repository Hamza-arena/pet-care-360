from datetime import date, datetime, time, timedelta

from flask import has_request_context
from sqlalchemy import or_

from app.models.appointments import Appointment
from app.models.clinic import Clinic, DoctorLeave, DoctorSchedule, DoctorScheduleException
from app.utils.staff import weekday_name
from app.utils.tenant import tenant_filter


def compute_appointment_window(appointment_date, appointment_time, duration_minutes=30):
    """Return (start_at, end_at) datetimes for an appointment slot."""
    dur = int(duration_minutes or 30)
    start_at = datetime.combine(appointment_date, appointment_time)
    end_at = start_at + timedelta(minutes=dur)
    return start_at, end_at


def _effective_window(apt: Appointment):
    if apt.start_at and apt.end_at:
        return apt.start_at, apt.end_at
    dur = (
        getattr(apt, 'duration_minutes', None)
        or (apt.appointment_type.duration_minutes if apt.appointment_type and apt.appointment_type.duration_minutes else None)
        or 30
    )
    return compute_appointment_window(apt.appointment_date, apt.appointment_time, dur)


def _merge_intervals(intervals: list[tuple[time, time]]) -> list[tuple[time, time]]:
    """Sort and merge overlapping or adjacent (start_time, end_time) intervals."""
    valid = sorted((s, e) for s, e in intervals if s and e and e > s)
    if not valid:
        return []
    merged = [valid[0]]
    for s, e in valid[1:]:
        prev_s, prev_e = merged[-1]
        if s <= prev_e:
            merged[-1] = (prev_s, max(prev_e, e))
        else:
            merged.append((s, e))
    return merged


def _subtract_intervals(
    base: list[tuple[time, time]],
    blocks: list[tuple[time, time]],
) -> list[tuple[time, time]]:
    """Subtract blocking intervals from base working windows."""
    result = list(base)
    for b_start, b_end in _merge_intervals(blocks):
        next_res = []
        for w_start, w_end in result:
            if b_end <= w_start or b_start >= w_end:
                next_res.append((w_start, w_end))
            else:
                if b_start > w_start:
                    next_res.append((w_start, b_start))
                if b_end < w_end:
                    next_res.append((b_end, w_end))
        result = next_res
    return result


def get_effective_doctor_windows(clinic_id: int, doctor_id: int, target_date: date):
    """Calculate effective working (start_time, end_time) windows for a doctor on a specific date.

    Returns (windows, block_reason, max_capacity, blocking_exceptions):
      - windows: sorted list of (time, time) available intervals
      - block_reason: string reason if completely unavailable, else None
      - max_capacity: int daily capacity (0 if unlimited/fallback)
      - blocking_exceptions: list of active DoctorScheduleException rows affecting this day
    """
    from app.extensions import db

    if not clinic_id or not doctor_id or not target_date:
        return [], None, 0, []

    clinic = db.session.get(Clinic, clinic_id)

    # Query all Approved exceptions covering target_date (clinic-wide or this doctor)
    exceptions = (
        DoctorScheduleException.query_active()
        .filter(
            DoctorScheduleException.clinic_id == clinic_id,
            DoctorScheduleException.status == 'Approved',
            DoctorScheduleException.start_date <= target_date,
            DoctorScheduleException.end_date >= target_date,
            or_(
                DoctorScheduleException.doctor_id == doctor_id,
                DoctorScheduleException.doctor_id.is_(None),
            ),
        )
        .order_by(DoctorScheduleException.start_time.asc())
        .all()
    )

    # 1. Clinic-wide full-day closures / public holidays take highest priority
    for ex in exceptions:
        if ex.is_clinic_wide and ex.exception_type in ('public_holiday', 'clinic_closure') and not (ex.start_time and ex.end_time):
            reason = f' ({ex.reason})' if ex.reason else ''
            return [], f'{ex.type_label}{reason} on {target_date.isoformat()}.', 0, [ex]

    # 2. Existing Level 1 DoctorLeave table (backward compatibility)
    leave = (
        DoctorLeave.query_active()
        .filter(
            DoctorLeave.clinic_id == clinic_id,
            DoctorLeave.doctor_id == doctor_id,
            DoctorLeave.start_date <= target_date,
            DoctorLeave.end_date >= target_date,
        )
        .first()
    )
    if leave:
        reason = f' ({leave.reason})' if leave.reason else ''
        return [], f'Doctor is on leave{reason} on {target_date.isoformat()}.', 0, []

    # 3. Doctor-specific full-day unavailability
    for ex in exceptions:
        if ex.doctor_id == doctor_id and (
            ex.exception_type == 'full_day_leave'
            or (ex.exception_type == 'emergency_unavailable' and not (ex.start_time and ex.end_time))
        ):
            reason = f' ({ex.reason})' if ex.reason else ''
            return [], f'{ex.type_label}{reason} on {target_date.isoformat()}.', 0, [ex]

    # 4. Base working windows: custom_hours replaces Level 1 DoctorSchedule for this date
    custom_windows = [
        (ex.start_time, ex.end_time)
        for ex in exceptions
        if ex.doctor_id == doctor_id and ex.exception_type == 'custom_hours' and ex.start_time and ex.end_time
    ]

    max_cap = 0
    if custom_windows:
        base_windows = list(custom_windows)
    else:
        has_any_schedule = (
            DoctorSchedule.query.filter(
                DoctorSchedule.clinic_id == clinic_id,
                DoctorSchedule.doctor_id == doctor_id,
                DoctorSchedule.deleted_at.is_(None),
            ).first()
            is not None
        )
        if has_any_schedule:
            shifts = (
                DoctorSchedule.query.filter(
                    DoctorSchedule.clinic_id == clinic_id,
                    DoctorSchedule.doctor_id == doctor_id,
                    DoctorSchedule.day_of_week == target_date.weekday(),
                    DoctorSchedule.is_available.is_(True),
                    DoctorSchedule.deleted_at.is_(None),
                )
                .order_by(DoctorSchedule.start_time)
                .all()
            )
            base_windows = [(s.start_time, s.end_time) for s in shifts]
            max_cap = sum((s.max_appointments or 0) for s in shifts)
        else:
            start_default = clinic.working_hours_start if clinic and clinic.working_hours_start else time(9, 0)
            end_default = clinic.working_hours_end if clinic and clinic.working_hours_end else time(17, 0)
            base_windows = [(start_default, end_default)]

    # 5. Add extra_hours on top of base windows and merge
    extra_windows = [
        (ex.start_time, ex.end_time)
        for ex in exceptions
        if ex.doctor_id == doctor_id and ex.exception_type == 'extra_hours' and ex.start_time and ex.end_time
    ]
    merged_working = _merge_intervals(base_windows + extra_windows)

    if not merged_working:
        return [], f'No available shift on {weekday_name(target_date.weekday())}.', 0, exceptions

    # 6. Subtract time-scoped blocking exceptions
    timed_blocks = []
    blocking_exs = []
    for ex in exceptions:
        if ex.start_time and ex.end_time and ex.exception_type in (
            'partial_day_leave',
            'emergency_unavailable',
            'extra_break',
            'slot_block',
            'public_holiday',
            'clinic_closure',
        ):
            timed_blocks.append((ex.start_time, ex.end_time))
            blocking_exs.append(ex)

    effective = _subtract_intervals(merged_working, timed_blocks)
    if not effective:
        return [], f'All working hours blocked by schedule exceptions on {target_date.isoformat()}.', max_cap, blocking_exs

    return effective, None, max_cap, blocking_exs


def check_appointment_conflict(
    doctor_id,
    appointment_date,
    appointment_time,
    duration_minutes=30,
    room_id=None,
    pet_id=None,
    clinic_id=None,
    exclude_appointment_id=None,
    allow_doctor_override=False,
):
    """Check in SQL if the requested slot conflicts with an active appointment for the doctor, pet, or room."""
    from app.extensions import db

    buffer_mins = 0
    if clinic_id:
        clinic = db.session.get(Clinic, clinic_id)
        buffer_mins = int(getattr(clinic, 'appointment_buffer_minutes', 0) or 0)

    new_start, new_end = compute_appointment_window(appointment_date, appointment_time, duration_minutes)
    new_end_buf = new_end + timedelta(minutes=buffer_mins)

    query = Appointment.query_active().filter(
        Appointment.appointment_date == appointment_date,
        Appointment.status.notin_(['Cancelled', 'No-Show']),
    )
    if clinic_id is not None:
        query = query.filter(Appointment.clinic_id == clinic_id)
    elif has_request_context():
        query = tenant_filter(query, Appointment)

    if exclude_appointment_id:
        query = query.filter(Appointment.id != exclude_appointment_id)

    entity_filters = []
    if not allow_doctor_override and doctor_id:
        entity_filters.append(Appointment.doctor_id == doctor_id)
    if pet_id:
        entity_filters.append(Appointment.pet_id == pet_id)
    if room_id and int(room_id) > 0:
        entity_filters.append(Appointment.room_id == int(room_id))

    if not entity_filters:
        return None

    query = query.filter(or_(*entity_filters))
    query = query.filter(
        or_(
            Appointment.start_at.is_(None),
            (Appointment.start_at < new_end_buf) & (Appointment.end_at > new_start),
        )
    )

    candidates = query.all()
    for apt in candidates:
        apt_start, apt_end = _effective_window(apt)
        apt_end_buf = apt_end + timedelta(minutes=buffer_mins)
        if not (new_start < apt_end_buf and new_end_buf > apt_start):
            continue

        if not allow_doctor_override and doctor_id and apt.doctor_id == doctor_id:
            doc_name = f"Dr. {apt.doctor.first_name}" if apt.doctor else 'Selected doctor'
            return (
                f"Doctor schedule conflict: {doc_name} is already booked "
                f"{apt_start.strftime('%H:%M')}-{apt_end.strftime('%H:%M')}."
            )
        if pet_id and apt.pet_id == pet_id:
            return (
                f"Patient overlap: This pet already has an appointment from "
                f"{apt_start.strftime('%H:%M')} to {apt_end.strftime('%H:%M')}."
            )
        if room_id and int(room_id) > 0 and apt.room_id == int(room_id):
            return (
                f"Room schedule conflict: Selected room is already occupied from "
                f"{apt_start.strftime('%H:%M')} to {apt_end.strftime('%H:%M')}."
            )

    return None


def check_doctor_schedule_status(clinic_id, doctor, target_date, target_time=None, duration_minutes=30):
    """Return (warning_message, is_strict_block) for doctor schedule, exceptions, and daily capacity."""
    if not clinic_id or not doctor or not target_date:
        return None, False

    from app.extensions import db
    clinic = db.session.get(Clinic, clinic_id)
    strict = bool(clinic and getattr(clinic, 'strict_schedule_mode', False))
    doc_label = f'Dr. {doctor.first_name} {doctor.last_name}'

    windows, block_reason, max_cap, blocking_exs = get_effective_doctor_windows(clinic_id, doctor.id, target_date)
    if not windows:
        suffix = '' if strict else ' You can still override and book.'
        return f'{doc_label}: {block_reason}{suffix}', strict

    if target_time is not None:
        slot_end_dt = datetime.combine(target_date, target_time) + timedelta(minutes=int(duration_minutes or 30))
        if slot_end_dt.date() != target_date:
            in_window = False
        else:
            slot_end_t = slot_end_dt.time()
            in_window = any(w_start <= target_time and slot_end_t <= w_end for w_start, w_end in windows)

        if not in_window:
            # Check if specifically blocked by a timed exception for a clearer message
            for ex in blocking_exs:
                if ex.start_time and ex.end_time and target_time < ex.end_time and (
                    slot_end_dt.date() > target_date or slot_end_dt.time() > ex.start_time
                ):
                    reason_txt = f' ({ex.reason})' if ex.reason else ''
                    suffix = '' if strict else ' You can still override and book.'
                    return (
                        f"{doc_label} is unavailable due to {ex.type_label}{reason_txt} "
                        f"from {ex.start_time.strftime('%H:%M')} to {ex.end_time.strftime('%H:%M')}.{suffix}",
                        strict,
                    )

            win_str = ', '.join(f"{s.strftime('%H:%M')}-{e.strftime('%H:%M')}" for s, e in windows)
            day_label = weekday_name(target_date.weekday())
            suffix = '' if strict else ' You can still override and book.'
            return f"Selected time is outside {doc_label}'s {day_label} availability ({win_str}).{suffix}", strict

    if max_cap > 0:
        booked = (
            Appointment.query_active()
            .filter(
                Appointment.clinic_id == clinic_id,
                Appointment.doctor_id == doctor.id,
                Appointment.appointment_date == target_date,
                Appointment.status.notin_(['Cancelled', 'No-Show']),
            )
            .count()
        )
        if booked >= max_cap:
            suffix = '' if strict else ' You can still override and book.'
            return f'{doc_label} has reached daily capacity ({booked}/{max_cap}) on {target_date.isoformat()}.{suffix}', strict

    return None, False


def get_doctor_day_slots(clinic_id, doctor_id, target_date, duration_minutes=30, exclude_appointment_id=None):
    """Return list of slot dicts ({'time': 'HH:MM', 'available': bool, 'reason': str|None}) for doctor/day."""
    from app.extensions import db

    if target_date < date.today():
        return []

    dur = max(5, int(duration_minutes or 30))
    clinic = db.session.get(Clinic, clinic_id) if clinic_id else None
    buffer_mins = int(getattr(clinic, 'appointment_buffer_minutes', 0) or 0) if clinic else 0

    windows, _, _, _ = get_effective_doctor_windows(clinic_id, doctor_id, target_date)
    if not windows:
        return []

    existing_q = Appointment.query_active().filter(
        Appointment.clinic_id == clinic_id,
        Appointment.doctor_id == doctor_id,
        Appointment.appointment_date == target_date,
        Appointment.status.notin_(['Cancelled', 'No-Show']),
    )
    if exclude_appointment_id:
        existing_q = existing_q.filter(Appointment.id != exclude_appointment_id)
    existing_windows = [
        (s, e + timedelta(minutes=buffer_mins))
        for s, e in (_effective_window(a) for a in existing_q.all())
    ]

    now_dt = datetime.now() - timedelta(minutes=5)
    is_today = target_date == date.today()

    slots = []
    seen = set()
    step = timedelta(minutes=dur + buffer_mins)
    for win_start, win_end in windows:
        cur = datetime.combine(target_date, win_start)
        end_dt = datetime.combine(target_date, win_end)
        while cur + timedelta(minutes=dur) <= end_dt:
            label = cur.strftime('%H:%M')
            if label not in seen:
                seen.add(label)
                if is_today and cur < now_dt:
                    cur += step
                    continue
                slot_end = cur + timedelta(minutes=dur + buffer_mins)
                booked = any(cur < ex_end and slot_end > ex_start for ex_start, ex_end in existing_windows)
                slots.append({
                    'time': label,
                    'available': not booked,
                    'reason': 'Booked' if booked else None,
                })
            cur += step

    return slots


def get_next_free_slots(clinic_id, doctor_id, target_date, after_time=None, duration_minutes=30, limit=3, exclude_appointment_id=None):
    """Return up to `limit` free HH:MM slot strings for the doctor on `target_date`."""
    slots = get_doctor_day_slots(
        clinic_id,
        doctor_id,
        target_date,
        duration_minutes=duration_minutes,
        exclude_appointment_id=exclude_appointment_id,
    )
    free = [s['time'] for s in slots if s['available']]
    if after_time:
        after_str = after_time.strftime('%H:%M')
        after_list = [t for t in free if t >= after_str]
        if len(after_list) >= limit:
            return after_list[:limit]
        before_list = [t for t in free if t < after_str]
        return (after_list + before_list)[:limit]
    return free[:limit]


def find_exception_conflicting_appointments(
    clinic_id: int,
    doctor_id: int | None,
    exception_type: str,
    start_date: date,
    end_date: date,
    start_time: time | None = None,
    end_time: time | None = None,
) -> list[Appointment]:
    """Find active appointments that would be impacted by an approved schedule exception."""
    if exception_type == 'extra_hours':
        return []

    query = Appointment.query_active().filter(
        Appointment.clinic_id == clinic_id,
        Appointment.appointment_date >= start_date,
        Appointment.appointment_date <= end_date,
        Appointment.status.in_(['Scheduled', 'Waiting', 'Checked-In']),
    )
    if doctor_id is not None:
        query = query.filter(Appointment.doctor_id == doctor_id)

    candidates = query.order_by(Appointment.appointment_date.asc(), Appointment.appointment_time.asc()).all()

    # Full-day unavailability or clinic-wide full-day closure affects all candidates
    if exception_type in ('full_day_leave',) or (
        exception_type in ('emergency_unavailable', 'public_holiday', 'clinic_closure')
        and not (start_time and end_time)
    ):
        return candidates

    affected = []
    for apt in candidates:
        apt_start_dt, apt_end_dt = _effective_window(apt)
        apt_s = apt_start_dt.time()
        apt_e = apt_end_dt.time()
        if exception_type == 'custom_hours' and start_time and end_time:
            if apt_s < start_time or apt_e > end_time:
                affected.append(apt)
        elif start_time and end_time:
            if apt_s < end_time and apt_e > start_time:
                affected.append(apt)
    return affected
