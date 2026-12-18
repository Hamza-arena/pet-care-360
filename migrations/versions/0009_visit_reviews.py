"""One review per appointment with private revision and moderation history."""
from alembic import op
import sqlalchemy as sa

revision = "0009_visit_reviews"
down_revision = "0008_appointments"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "visit_reviews",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("appointment_id", sa.String(32), sa.ForeignKey("appointments.id"), unique=True, nullable=False),
        sa.Column("rating", sa.Integer, nullable=False),
        sa.Column("body", sa.String(1500), nullable=False),
        sa.Column("response", sa.String(1500)),
        sa.Column("response_hidden", sa.Boolean, nullable=False),
        sa.Column("hidden", sa.Boolean, nullable=False),
        sa.Column("reported", sa.Boolean, nullable=False),
        sa.Column("appeal", sa.String(12), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name="ck_visit_rating"),
    )
    op.create_table(
        "visit_review_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("review_id", sa.String(32), sa.ForeignKey("visit_reviews.id"), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("owner_id", sa.Integer, sa.ForeignKey("pet_owners.id")),
        sa.Column("admin_id", sa.Integer, sa.ForeignKey("admin_users.id")),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("note", sa.String(1500), nullable=False),
        sa.Column("rating", sa.Integer),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("review_id", "revision", name="uq_visit_review_revision"),
    )


def downgrade():
    op.drop_table("visit_review_events")
    op.drop_table("visit_reviews")
