"""Make clinic max_pets/max_users nullable overrides and clear stale defaults.

Revision ID: l3m4n5o6p7q8
Revises: k2l3m4n5o6p7
Create Date: 2026-11-29 00:15:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'l3m4n5o6p7q8'
down_revision = 'k2l3m4n5o6p7'
branch_labels = None
depends_on = None

_PLAN_DEFAULTS = {
    'Trial': (100, 3),
    'Starter': (100, 3),
    'Professional': (1000, 10),
    'Enterprise': (100000, 100),
}


def upgrade():
    with op.batch_alter_table('clinics') as batch_op:
        batch_op.alter_column('max_pets', existing_type=sa.Integer(), nullable=True)
        batch_op.alter_column('max_users', existing_type=sa.Integer(), nullable=True)

    conn = op.get_bind()
    clinics = sa.table(
        'clinics',
        sa.column('id', sa.Integer),
        sa.column('subscription_plan', sa.String),
        sa.column('max_pets', sa.Integer),
        sa.column('max_users', sa.Integer),
    )
    rows = conn.execute(sa.select(clinics.c.id, clinics.c.subscription_plan, clinics.c.max_pets, clinics.c.max_users)).fetchall()
    for row in rows:
        plan_pets, plan_users = _PLAN_DEFAULTS.get(row.subscription_plan or 'Trial', (100, 3))
        new_pets = None if row.max_pets in (100, plan_pets) else row.max_pets
        new_users = None if row.max_users in (3, plan_users) else row.max_users
        if new_pets != row.max_pets or new_users != row.max_users:
            conn.execute(
                clinics.update().where(clinics.c.id == row.id).values(max_pets=new_pets, max_users=new_users)
            )


def downgrade():
    conn = op.get_bind()
    clinics = sa.table(
        'clinics',
        sa.column('id', sa.Integer),
        sa.column('subscription_plan', sa.String),
        sa.column('max_pets', sa.Integer),
        sa.column('max_users', sa.Integer),
    )
    rows = conn.execute(sa.select(clinics.c.id, clinics.c.subscription_plan, clinics.c.max_pets, clinics.c.max_users)).fetchall()
    for row in rows:
        plan_pets, plan_users = _PLAN_DEFAULTS.get(row.subscription_plan or 'Trial', (100, 3))
        pets_val = row.max_pets if row.max_pets is not None else plan_pets
        users_val = row.max_users if row.max_users is not None else plan_users
        if pets_val != row.max_pets or users_val != row.max_users:
            conn.execute(
                clinics.update().where(clinics.c.id == row.id).values(max_pets=pets_val, max_users=users_val)
            )

    with op.batch_alter_table('clinics') as batch_op:
        batch_op.alter_column('max_pets', existing_type=sa.Integer(), nullable=False)
        batch_op.alter_column('max_users', existing_type=sa.Integer(), nullable=False)
