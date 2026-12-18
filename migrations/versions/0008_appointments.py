"""Branch booking policy, local capacity and durable clinic requests."""
from alembic import op
import sqlalchemy as sa

revision = "0008_appointments"
down_revision = "0007_branch_availability"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "booking_policies",
        sa.Column("place_id", sa.Integer, sa.ForeignKey("places.id"), primary_key=True, autoincrement=False),
        sa.Column("mode", sa.String(16), nullable=False),
    )
    op.create_table(
        "booking_slots",
        sa.Column("place_id", sa.Integer, sa.ForeignKey("places.id"), primary_key=True),
        sa.Column("starts_at", sa.BigInteger, primary_key=True),
        sa.Column("capacity", sa.Integer, nullable=False),
        sa.Column("reserved", sa.Integer, nullable=False),
        sa.CheckConstraint("capacity > 0 AND reserved >= 0 AND reserved <= capacity", name="ck_slot_capacity"),
    )
    op.create_table(
        "appointments",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("place_id", sa.Integer, sa.ForeignKey("places.id"), nullable=False),
        sa.Column("owner_id", sa.Integer, sa.ForeignKey("pet_owners.id"), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("starts_at", sa.BigInteger, nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("request_key", sa.String(32), nullable=False),
        sa.Column("pending_action", sa.String(16)),
        sa.Column("target_start", sa.BigInteger),
        sa.Column("external_id", sa.String(100)),
        sa.Column("clinic_version", sa.BigInteger, nullable=False),
        sa.UniqueConstraint("place_id", "external_id", name="uq_clinic_reference"),
    )
    for key in ("place_id", "owner_id"):
        op.create_index("ix_appointments_" + key, "appointments", [key])
    op.create_table(
        "appointment_history",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("appointment_id", sa.String(32), sa.ForeignKey("appointments.id"), nullable=False),
        sa.Column("actor", sa.String(40), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("starts_at", sa.BigInteger, nullable=False),
        sa.Column("request_key", sa.String(32), unique=True),
        sa.Column("event_key", sa.String(130), unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_appointment_history_appointment_id", "appointment_history", ["appointment_id"])


def downgrade():
    for table in ("appointment_history", "appointments", "booking_slots", "booking_policies"):
        op.drop_table(table)
