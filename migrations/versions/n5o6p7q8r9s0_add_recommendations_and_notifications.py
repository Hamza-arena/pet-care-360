"""Add AppointmentType.required_specialization, patient_notifications, and appointment_reschedule_requests.

Revision ID: n5o6p7q8r9s0
Revises: m4n5o6p7q8r9
Create Date: 2026-12-02 22:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'n5o6p7q8r9s0'
down_revision = 'm4n5o6p7q8r9'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('appointment_types', schema=None) as batch_op:
        batch_op.add_column(sa.Column('required_specialization', sa.String(length=100), nullable=True))

    op.create_table(
        'patient_notifications',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('clinic_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('owner_id', sa.Integer(), nullable=True),
        sa.Column('appointment_id', sa.Integer(), nullable=True),
        sa.Column('title', sa.String(length=150), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('channel', sa.String(length=20), nullable=False, server_default='in_app'),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='pending'),
        sa.Column('error_message', sa.String(length=255), nullable=True),
        sa.Column('read_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['clinic_id'], ['clinics.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.ForeignKeyConstraint(['owner_id'], ['owners.id']),
        sa.ForeignKeyConstraint(['appointment_id'], ['appointments.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('patient_notifications', schema=None) as batch_op:
        batch_op.create_index('ix_patient_notifications_clinic_id', ['clinic_id'])
        batch_op.create_index('ix_patient_notifications_user_id', ['user_id'])
        batch_op.create_index('ix_patient_notifications_owner_id', ['owner_id'])
        batch_op.create_index('ix_patient_notifications_appointment_id', ['appointment_id'])
        batch_op.create_index('ix_patient_notifications_status', ['status'])

    op.create_table(
        'appointment_reschedule_requests',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('clinic_id', sa.Integer(), nullable=False),
        sa.Column('appointment_id', sa.Integer(), nullable=False),
        sa.Column('exception_id', sa.Integer(), nullable=True),
        sa.Column('reason', sa.String(length=255), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False, server_default='Pending_Patient'),
        sa.Column('patient_response_note', sa.String(length=255), nullable=True),
        sa.Column('resolved_by', sa.Integer(), nullable=True),
        sa.Column('resolved_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['clinic_id'], ['clinics.id']),
        sa.ForeignKeyConstraint(['appointment_id'], ['appointments.id']),
        sa.ForeignKeyConstraint(['exception_id'], ['doctor_schedule_exceptions.id']),
        sa.ForeignKeyConstraint(['resolved_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('appointment_reschedule_requests', schema=None) as batch_op:
        batch_op.create_index('ix_appointment_reschedule_requests_clinic_id', ['clinic_id'])
        batch_op.create_index('ix_appointment_reschedule_requests_appointment_id', ['appointment_id'])
        batch_op.create_index('ix_appointment_reschedule_requests_status', ['status'])


def downgrade():
    with op.batch_alter_table('appointment_reschedule_requests', schema=None) as batch_op:
        batch_op.drop_index('ix_appointment_reschedule_requests_status')
        batch_op.drop_index('ix_appointment_reschedule_requests_appointment_id')
        batch_op.drop_index('ix_appointment_reschedule_requests_clinic_id')
    op.drop_table('appointment_reschedule_requests')

    with op.batch_alter_table('patient_notifications', schema=None) as batch_op:
        batch_op.drop_index('ix_patient_notifications_status')
        batch_op.drop_index('ix_patient_notifications_appointment_id')
        batch_op.drop_index('ix_patient_notifications_owner_id')
        batch_op.drop_index('ix_patient_notifications_user_id')
        batch_op.drop_index('ix_patient_notifications_clinic_id')
    op.drop_table('patient_notifications')

    with op.batch_alter_table('appointment_types', schema=None) as batch_op:
        batch_op.drop_column('required_specialization')
