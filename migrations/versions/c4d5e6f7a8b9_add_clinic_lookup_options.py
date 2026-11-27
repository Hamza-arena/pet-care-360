"""Add clinic-managed lookup options and seed pharmacy categories.

Revision ID: c4d5e6f7a8b9
Revises: b2c3d4e5f6a7
"""
from alembic import op
import sqlalchemy as sa


revision = 'c4d5e6f7a8b9'
down_revision = 'b2c3d4e5f6a7'
branch_labels = None
depends_on = None


DEFAULT_CATEGORIES = (
    'Antibiotic', 'Analgesic', 'Anti-inflammatory', 'Vaccine', 'Supplement',
    'Antiparasitic', 'Dermatological', 'Other',
)


def upgrade():
    op.create_table(
        'lookup_options',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('clinic_id', sa.Integer(), sa.ForeignKey('clinics.id'), nullable=False),
        sa.Column('kind', sa.String(length=40), nullable=False),
        sa.Column('name', sa.String(length=80), nullable=False),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('clinic_id', 'kind', 'name', name='uq_lookup_option_clinic_kind_name'),
    )
    op.create_index('ix_lookup_options_clinic_id', 'lookup_options', ['clinic_id'])
    op.create_index('ix_lookup_options_kind', 'lookup_options', ['kind'])
    op.create_index('ix_lookup_option_clinic_kind', 'lookup_options', ['clinic_id', 'kind'])

    # Preserve the existing pharmacy categories as editable, clinic-owned rows.
    bind = op.get_bind()
    clinics = bind.execute(sa.text('SELECT id FROM clinics')).fetchall()
    for (clinic_id,) in clinics:
        for name in DEFAULT_CATEGORIES:
            bind.execute(
                sa.text(
                    'INSERT INTO lookup_options (clinic_id, kind, name, created_at, updated_at) '
                    'VALUES (:clinic_id, :kind, :name, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)'
                ),
                {'clinic_id': clinic_id, 'kind': 'pharmacy_category', 'name': name},
            )


def downgrade():
    op.drop_index('ix_lookup_option_clinic_kind', table_name='lookup_options')
    op.drop_index('ix_lookup_options_kind', table_name='lookup_options')
    op.drop_index('ix_lookup_options_clinic_id', table_name='lookup_options')
    op.drop_table('lookup_options')
