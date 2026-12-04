"""Add doctor_schedule_exceptions table and clinic appointment_buffer_minutes.

Revision ID: m4n5o6p7q8r9
Revises: l3m4n5o6p7q8
Create Date: 2026-12-02 21:45:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'm4n5o6p7q8r9'
down_revision = 'l3m4n5o6p7q8'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('clinics', schema=None) as batch_op:
        batch_op.add_column(sa.Column('appointment_buffer_minutes', sa.Integer(), nullable=False, server_default='0'))

    op.create_table(
        'doctor_schedule_exceptions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('clinic_id', sa.Integer(), nullable=False),
        sa.Column('doctor_id', sa.Integer(), nullable=True),
        sa.Column('exception_type', sa.String(length=30), nullable=False),
        sa.Column('start_date', sa.Date(), nullable=False),
        sa.Column('end_date', sa.Date(), nullable=False),
        sa.Column('start_time', sa.Time(), nullable=True),
        sa.Column('end_time', sa.Time(), nullable=True),
        sa.Column('reason', sa.String(length=255), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='Approved'),
        sa.Column('requested_by', sa.Integer(), nullable=True),
        sa.Column('reviewed_by', sa.Integer(), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(), nullable=True),
        sa.Column('review_notes', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        sa.Column('deleted_by', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['clinic_id'], ['clinics.id']),
        sa.ForeignKeyConstraint(['doctor_id'], ['users.id']),
        sa.ForeignKeyConstraint(['requested_by'], ['users.id']),
        sa.ForeignKeyConstraint(['reviewed_by'], ['users.id']),
        sa.ForeignKeyConstraint(['deleted_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('doctor_schedule_exceptions', schema=None) as batch_op:
        batch_op.create_index('ix_doctor_schedule_exceptions_clinic_id', ['clinic_id'])
        batch_op.create_index('ix_doctor_schedule_exceptions_doctor_id', ['doctor_id'])
        batch_op.create_index('ix_doctor_schedule_exceptions_exception_type', ['exception_type'])
        batch_op.create_index('ix_doctor_schedule_exceptions_start_date', ['start_date'])
        batch_op.create_index('ix_doctor_schedule_exceptions_end_date', ['end_date'])
        batch_op.create_index('ix_doctor_schedule_exceptions_status', ['status'])


def downgrade():
    with op.batch_alter_table('doctor_schedule_exceptions', schema=None) as batch_op:
        batch_op.drop_index('ix_doctor_schedule_exceptions_status')
        batch_op.drop_index('ix_doctor_schedule_exceptions_end_date')
        batch_op.drop_index('ix_doctor_schedule_exceptions_start_date')
        batch_op.drop_index('ix_doctor_schedule_exceptions_exception_type')
        batch_op.drop_index('ix_doctor_schedule_exceptions_doctor_id')
        batch_op.drop_index('ix_doctor_schedule_exceptions_clinic_id')

    op.drop_table('doctor_schedule_exceptions')

    with op.batch_alter_table('clinics', schema=None) as batch_op:
        batch_op.drop_column('appointment_buffer_minutes')
