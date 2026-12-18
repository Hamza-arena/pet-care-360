"""Privacy-minimized business events and sandbox-only plan state."""
from alembic import op
import sqlalchemy as sa

revision = "0010_business_metrics"
down_revision = "0009_visit_reviews"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "business_metrics",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("business_id", sa.Integer, sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("place_id", sa.Integer, sa.ForeignKey("places.id"), nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
    )
    op.create_index("ix_metric_business_day_branch", "business_metrics", ["business_id", "day", "place_id"])
    op.create_table(
        "sandbox_subscriptions",
        sa.Column("business_id", sa.Integer, sa.ForeignKey("businesses.id"), primary_key=True, autoincrement=False),
        sa.Column("starts_at", sa.BigInteger, nullable=False),
        sa.Column("expires_at", sa.BigInteger, nullable=False),
        sa.Column("cancelled", sa.Boolean, nullable=False),
        sa.Column("sponsored_place_id", sa.Integer, sa.ForeignKey("places.id")),
        sa.Column("admin_id", sa.Integer, sa.ForeignKey("admin_users.id"), nullable=False),
    )
    op.create_index("ix_sandbox_subscriptions_sponsored_place_id", "sandbox_subscriptions", ["sponsored_place_id"])


def downgrade():
    op.drop_table("sandbox_subscriptions")
    op.drop_table("business_metrics")
