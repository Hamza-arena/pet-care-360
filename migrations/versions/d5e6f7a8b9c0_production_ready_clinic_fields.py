"""Add production ready clinic, staff, service, pet, and billing fields.

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
"""
from alembic import op
import sqlalchemy as sa


revision = 'd5e6f7a8b9c0'
down_revision = 'c4d5e6f7a8b9'
branch_labels = None
depends_on = None


def upgrade():
    # 1. Clinic table extensions
    with op.batch_alter_table('clinics') as batch_op:
        batch_op.add_column(sa.Column('logo_filename', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('invoice_prefix', sa.String(length=20), nullable=True, server_default='INV-'))
        batch_op.add_column(sa.Column('receipt_footer', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('appointment_slot_length', sa.Integer(), nullable=True, server_default='30'))
        batch_op.add_column(sa.Column('working_hours_start', sa.Time(), nullable=True))
        batch_op.add_column(sa.Column('working_hours_end', sa.Time(), nullable=True))

    # 2. Staff profiles extensions (vets and clinic personnel)
    with op.batch_alter_table('staff_profiles') as batch_op:
        batch_op.add_column(sa.Column('license_number', sa.String(length=50), nullable=True))
        batch_op.add_column(sa.Column('consultation_fee', sa.Numeric(precision=12, scale=2), nullable=True, server_default='0.00'))
        batch_op.add_column(sa.Column('cnic', sa.String(length=30), nullable=True))
        batch_op.add_column(sa.Column('joining_date', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('photo_filename', sa.String(length=255), nullable=True))

    # 3. Pets status (active, deceased)
    with op.batch_alter_table('pets') as batch_op:
        batch_op.add_column(sa.Column('status', sa.String(length=20), nullable=True, server_default='Active'))

    # 4. Invoices receipt PDF snapshot and void tracking
    with op.batch_alter_table('invoices') as batch_op:
        batch_op.add_column(sa.Column('doctor_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('receipt_pdf_path', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('receipt_generated_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('is_void', sa.Boolean(), nullable=True, server_default=sa.false()))
        batch_op.add_column(sa.Column('void_reason', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('voided_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('voided_by', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_invoices_doctor_id', 'users', ['doctor_id'], ['id'])
        batch_op.create_foreign_key('fk_invoices_voided_by', 'users', ['voided_by'], ['id'])

    # 5. PaymentMethod clinic tenancy
    with op.batch_alter_table('payment_methods') as batch_op:
        batch_op.add_column(sa.Column('clinic_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_payment_methods_clinic_id', 'clinics', ['clinic_id'], ['id'])

    # 6. Create clinic_services table
    op.create_table(
        'clinic_services',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('clinic_id', sa.Integer(), sa.ForeignKey('clinics.id'), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('code', sa.String(length=30), nullable=True),
        sa.Column('category', sa.String(length=50), nullable=False),
        sa.Column('price', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0.00'),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('duration_minutes', sa.Integer(), nullable=True, server_default='30'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        sa.Column('deleted_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_clinic_services_clinic_id', 'clinic_services', ['clinic_id'])
    op.create_index('ix_clinic_services_category', 'clinic_services', ['category'])

    # 7. Create medical_record_attachments table
    op.create_table(
        'medical_record_attachments',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('medical_record_id', sa.Integer(), sa.ForeignKey('medical_records.id'), nullable=False),
        sa.Column('file_name', sa.String(length=255), nullable=False),
        sa.Column('file_path', sa.String(length=255), nullable=False),
        sa.Column('file_type', sa.String(length=50), nullable=True),
        sa.Column('file_size', sa.Integer(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('uploaded_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_med_attachments_record_id', 'medical_record_attachments', ['medical_record_id'])


def downgrade():
    op.drop_index('ix_med_attachments_record_id', table_name='medical_record_attachments')
    op.drop_table('medical_record_attachments')

    op.drop_index('ix_clinic_services_category', table_name='clinic_services')
    op.drop_index('ix_clinic_services_clinic_id', table_name='clinic_services')
    op.drop_table('clinic_services')

    with op.batch_alter_table('payment_methods') as batch_op:
        batch_op.drop_constraint('fk_payment_methods_clinic_id', type_='foreignkey')
        batch_op.drop_column('clinic_id')

    with op.batch_alter_table('invoices') as batch_op:
        batch_op.drop_constraint('fk_invoices_voided_by', type_='foreignkey')
        batch_op.drop_constraint('fk_invoices_doctor_id', type_='foreignkey')
        batch_op.drop_column('voided_by')
        batch_op.drop_column('voided_at')
        batch_op.drop_column('void_reason')
        batch_op.drop_column('is_void')
        batch_op.drop_column('receipt_generated_at')
        batch_op.drop_column('receipt_pdf_path')
        batch_op.drop_column('doctor_id')

    with op.batch_alter_table('pets') as batch_op:
        batch_op.drop_column('status')

    with op.batch_alter_table('staff_profiles') as batch_op:
        batch_op.drop_column('photo_filename')
        batch_op.drop_column('joining_date')
        batch_op.drop_column('cnic')
        batch_op.drop_column('consultation_fee')
        batch_op.drop_column('license_number')

    with op.batch_alter_table('clinics') as batch_op:
        batch_op.drop_column('working_hours_end')
        batch_op.drop_column('working_hours_start')
        batch_op.drop_column('appointment_slot_length')
        batch_op.drop_column('receipt_footer')
        batch_op.drop_column('invoice_prefix')
        batch_op.drop_column('logo_filename')
