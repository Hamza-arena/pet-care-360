"""Branch-local schedules and independent emergency confirmations."""
from alembic import op
import sqlalchemy as sa

revision = "0007_branch_availability"
down_revision = "0006_provider_reviews"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "branch_availability",
        sa.Column("place_id", sa.Integer, sa.ForeignKey("places.id"), primary_key=True, autoincrement=False),
        sa.Column("zone", sa.String(80), nullable=False),
        sa.Column("weekly", sa.JSON, nullable=False),
        sa.Column("special", sa.JSON, nullable=False),
        sa.Column("emergency_capable", sa.Boolean, nullable=False),
        sa.Column("animals", sa.JSON, nullable=False),
        sa.Column("accepting", sa.Boolean),
        sa.Column("source", sa.String(40)),
        sa.Column("confirmed_at", sa.BigInteger),
        sa.Column("expires_at", sa.BigInteger),
    )


def downgrade():
    op.drop_table("branch_availability")
