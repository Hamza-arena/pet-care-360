"""Independent location checks and authorized single-building outlines."""
from alembic import op
import sqlalchemy as sa

revision = "0012_arrival_guides"
down_revision = "0011_pet_notices"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "arrival_guides",
        sa.Column("place_id", sa.Integer, sa.ForeignKey("places.id"), primary_key=True, autoincrement=False),
        sa.Column("location_digest", sa.String(64), nullable=False),
        sa.Column("entrance", sa.String(240), nullable=False),
        sa.Column("parking", sa.String(240), nullable=False),
        sa.Column("footprint", sa.JSON),
        sa.Column("evidence", sa.String(200), nullable=False),
        sa.Column("verified_by", sa.Integer, sa.ForeignKey("admin_users.id"), nullable=False),
        sa.Column("verified_at", sa.BigInteger, nullable=False),
    )


def downgrade():
    op.drop_table("arrival_guides")
