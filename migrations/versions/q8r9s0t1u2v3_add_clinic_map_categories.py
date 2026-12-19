"""Add clinic map categories (species served, 24/7 emergency).

Revision ID: q8r9s0t1u2v3
Revises: p7q8r9s0t1u2
"""
from alembic import op
import sqlalchemy as sa

revision = "q8r9s0t1u2v3"
down_revision = "p7q8r9s0t1u2"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("clinics") as batch:
        batch.add_column(sa.Column(
            "species_served", sa.String(10), nullable=False,
            server_default="both"))
        batch.add_column(sa.Column(
            "emergency_24_7", sa.Boolean(), nullable=False,
            server_default=sa.false()))


def downgrade():
    with op.batch_alter_table("clinics") as batch:
        batch.drop_column("emergency_24_7")
        batch.drop_column("species_served")
