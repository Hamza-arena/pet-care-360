"""Add latitude/longitude to clinics for public map discovery.

Revision ID: p7q8r9s0t1u2
Revises: o6p7q8r9s0t1
Create Date: 2026-12-19 18:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'p7q8r9s0t1u2'
down_revision = 'o6p7q8r9s0t1'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('clinics', schema=None) as batch_op:
        batch_op.add_column(sa.Column('latitude', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('longitude', sa.Float(), nullable=True))
        batch_op.create_index('ix_clinics_latitude', ['latitude'], unique=False)
        batch_op.create_index('ix_clinics_longitude', ['longitude'], unique=False)


def downgrade():
    with op.batch_alter_table('clinics', schema=None) as batch_op:
        batch_op.drop_index('ix_clinics_longitude')
        batch_op.drop_index('ix_clinics_latitude')
        batch_op.drop_column('longitude')
        batch_op.drop_column('latitude')
