"""Add clinic google_review_url.

Revision ID: r9s0t1u2v3w4
Revises: q8r9s0t1u2v3
"""
from alembic import op
import sqlalchemy as sa

revision = "r9s0t1u2v3w4"
down_revision = "q8r9s0t1u2v3"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("clinics") as batch:
        batch.add_column(sa.Column("google_review_url", sa.String(500), nullable=True))


def downgrade():
    with op.batch_alter_table("clinics") as batch:
        batch.drop_column("google_review_url")
