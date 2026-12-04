"""Appointment conflict hardening, duration snapshot, and queue token uniqueness

Revision ID: j1k2l3m4n5o6
Revises: i0j1k2l3m4n5
Create Date: 2026-11-28 20:46:00.000000

"""
from datetime import datetime, timedelta
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'j1k2l3m4n5o6'
down_revision = 'i0j1k2l3m4n5'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('clinics', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('strict_schedule_mode', sa.Boolean(), nullable=False, server_default=sa.false())
        )

    with op.batch_alter_table('appointments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('duration_minutes', sa.Integer(), nullable=False, server_default='30'))
        batch_op.add_column(sa.Column('start_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('end_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('is_override', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column('override_reason', sa.String(length=255), nullable=True))
        batch_op.create_index('ix_appointments_start_at', ['start_at'], unique=False)
        batch_op.create_index('ix_appointments_end_at', ['end_at'], unique=False)

    with op.batch_alter_table('queue_tokens', schema=None) as batch_op:
        batch_op.add_column(sa.Column('clinic_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('token_date', sa.Date(), nullable=True))
        batch_op.create_index('ix_queue_tokens_clinic_id', ['clinic_id'], unique=False)
        batch_op.create_index('ix_queue_tokens_token_date', ['token_date'], unique=False)

    # Data backfill: duration_minutes, start_at, end_at, and queue_tokens clinic_id/token_date
    bind = op.get_bind()
    type_rows = bind.execute(sa.text('SELECT id, duration_minutes FROM appointment_types')).fetchall()
    type_durations = {r[0]: (r[1] or 30) for r in type_rows}

    apt_rows = bind.execute(
        sa.text('SELECT id, clinic_id, appointment_type_id, appointment_date, appointment_time FROM appointments')
    ).fetchall()
    apt_meta = {}
    for apt_id, cid, type_id, apt_date, apt_time in apt_rows:
        dur = type_durations.get(type_id, 30)
        start_at = None
        end_at = None
        if apt_date is not None and apt_time is not None:
            if isinstance(apt_date, str):
                apt_date_obj = datetime.strptime(apt_date[:10], '%Y-%m-%d').date()
            else:
                apt_date_obj = apt_date
            if isinstance(apt_time, str):
                fmt = '%H:%M:%S' if len(apt_time) >= 8 else '%H:%M'
                apt_time_obj = datetime.strptime(apt_time[:8] if len(apt_time) >= 8 else apt_time[:5], fmt).time()
            else:
                apt_time_obj = apt_time
            start_at = datetime.combine(apt_date_obj, apt_time_obj)
            end_at = start_at + timedelta(minutes=dur)
            apt_meta[apt_id] = (cid, apt_date_obj)
        bind.execute(
            sa.text(
                'UPDATE appointments SET duration_minutes = :dur, start_at = :start_at, end_at = :end_at WHERE id = :id'
            ),
            {'dur': dur, 'start_at': start_at, 'end_at': end_at, 'id': apt_id},
        )

    qt_rows = bind.execute(sa.text('SELECT id, appointment_id, token_number FROM queue_tokens ORDER BY id')).fetchall()
    seen_tokens = set()
    for qt_id, apt_id, tok_num in qt_rows:
        meta = apt_meta.get(apt_id)
        if meta:
            cid, tdate = meta
            candidate = tok_num
            if (cid, tdate, candidate) in seen_tokens:
                seq = 1
                while (cid, tdate, f'Q-{seq:03d}') in seen_tokens:
                    seq += 1
                candidate = f'Q-{seq:03d}'
            seen_tokens.add((cid, tdate, candidate))
            bind.execute(
                sa.text('UPDATE queue_tokens SET clinic_id = :cid, token_date = :tdate, token_number = :tnum WHERE id = :id'),
                {'cid': cid, 'tdate': tdate, 'tnum': candidate, 'id': qt_id},
            )

    with op.batch_alter_table('queue_tokens', schema=None) as batch_op:
        batch_op.create_unique_constraint(
            'uq_queue_token_clinic_date_num',
            ['clinic_id', 'token_date', 'token_number'],
        )

    if bind.dialect.name == 'postgresql':
        op.execute('CREATE EXTENSION IF NOT EXISTS btree_gist')
        op.execute(
            """
            ALTER TABLE appointments
            ADD CONSTRAINT uq_appointments_doctor_no_overlap
            EXCLUDE USING gist (
                doctor_id WITH =,
                tsrange(start_at, end_at) WITH &&
            )
            WHERE (status NOT IN ('Cancelled', 'No-Show') AND deleted_at IS NULL AND NOT is_override)
            """
        )


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        op.execute('ALTER TABLE appointments DROP CONSTRAINT IF EXISTS uq_appointments_doctor_no_overlap')

    with op.batch_alter_table('queue_tokens', schema=None) as batch_op:
        batch_op.drop_constraint('uq_queue_token_clinic_date_num', type_='unique')
        batch_op.drop_index('ix_queue_tokens_token_date')
        batch_op.drop_index('ix_queue_tokens_clinic_id')
        batch_op.drop_column('token_date')
        batch_op.drop_column('clinic_id')

    with op.batch_alter_table('appointments', schema=None) as batch_op:
        batch_op.drop_index('ix_appointments_end_at')
        batch_op.drop_index('ix_appointments_start_at')
        batch_op.drop_column('override_reason')
        batch_op.drop_column('is_override')
        batch_op.drop_column('end_at')
        batch_op.drop_column('start_at')
        batch_op.drop_column('duration_minutes')

    with op.batch_alter_table('clinics', schema=None) as batch_op:
        batch_op.drop_column('strict_schedule_mode')
