"""Add PostgreSQL pg_trgm GIN indexes and missing clinic_id indexes

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-11-26 22:22:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'e6f7a8b9c0d1'
down_revision = 'd5e6f7a8b9c0'
branch_labels = None
depends_on = None

TRGM_INDEXES = [
    ('ix_pets_name_trgm', 'pets', 'name'),
    ('ix_pets_microchip_trgm', 'pets', 'microchip_number'),
    ('ix_owners_first_name_trgm', 'owners', 'first_name'),
    ('ix_owners_last_name_trgm', 'owners', 'last_name'),
    ('ix_owners_phone_trgm', 'owners', 'phone'),
    ('ix_owners_email_trgm', 'owners', 'email'),
    ('ix_medicines_name_trgm', 'medicines', 'name'),
    ('ix_medicines_generic_name_trgm', 'medicines', 'generic_name'),
]

CLINIC_ID_TABLES = [
    'owners',
    'medicines',
    'appointments',
    'medical_records',
    'lab_orders',
    'invoices',
    'users',
    'rooms',
    'payment_methods',
]


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    # Add missing clinic_id indexes across all dialects
    for table in CLINIC_ID_TABLES:
        if table not in existing_tables:
            continue
        cols = {c['name'] for c in inspector.get_columns(table)}
        if 'clinic_id' not in cols:
            continue
        indexes = inspector.get_indexes(table)
        has_clinic_idx = any('clinic_id' in (idx.get('column_names') or []) for idx in indexes)
        if not has_clinic_idx:
            op.create_index(f'ix_{table}_clinic_id_idx', table, ['clinic_id'])

    # PostgreSQL-only pg_trgm extension and GIN trigram indexes
    if bind.dialect.name == 'postgresql':
        op.execute('CREATE EXTENSION IF NOT EXISTS pg_trgm')
        for idx_name, table, col in TRGM_INDEXES:
            op.execute(
                f'CREATE INDEX IF NOT EXISTS {idx_name} ON {table} USING gin ({col} gin_trgm_ops)'
            )


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        for idx_name, _, _ in TRGM_INDEXES:
            op.execute(f'DROP INDEX IF EXISTS {idx_name}')

    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    for table in CLINIC_ID_TABLES:
        if table not in existing_tables:
            continue
        idx_name = f'ix_{table}_clinic_id_idx'
        indexes = {idx['name'] for idx in inspector.get_indexes(table)}
        if idx_name in indexes:
            op.drop_index(idx_name, table_name=table)
