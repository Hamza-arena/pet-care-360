"""Add doctor_leaves table

Revision ID: k2l3m4n5o6p7
Revises: j1k2l3m4n5o6
Create Date: 2026-11-28 21:44:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'k2l3m4n5o6p7'
down_revision = 'j1k2l3m4n5o6'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'doctor_leaves',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('clinic_id', sa.Integer(), nullable=False),
        sa.Column('doctor_id', sa.Integer(), nullable=False),
        sa.Column('start_date', sa.Date(), nullable=False),
        sa.Column('end_date', sa.Date(), nullable=False),
        sa.Column('reason', sa.String(length=255), nullable=True),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        sa.Column('deleted_by', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['clinic_id'], ['clinics.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.ForeignKeyConstraint(['doctor_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_doctor_leaves_clinic_id', 'doctor_leaves', ['clinic_id'], unique=False)
    op.create_index('ix_doctor_leaves_doctor_id', 'doctor_leaves', ['doctor_id'], unique=False)
    op.create_index('ix_doctor_leaves_start_date', 'doctor_leaves', ['start_date'], unique=False)
    op.create_index('ix_doctor_leaves_end_date', 'doctor_leaves', ['end_date'], unique=False)


def downgrade():
    op.drop_index('ix_doctor_leaves_end_date', table_name='doctor_leaves')
    op.drop_index('ix_doctor_leaves_start_date', table_name='doctor_leaves')
    op.drop_index('ix_doctor_leaves_doctor_id', table_name='doctor_leaves')
    op.drop_index('ix_doctor_leaves_clinic_id', table_name='doctor_leaves')
    op.drop_table('doctor_leaves')
