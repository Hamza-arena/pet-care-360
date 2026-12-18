"""Moderated Lost & Found notices, private replies and opt-in mock delivery."""
from alembic import op
import sqlalchemy as sa

revision = "0011_pet_notices"
down_revision = "0010_business_metrics"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "pet_notices",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.Integer, sa.ForeignKey("pet_owners.id"), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("animal", sa.String(16), nullable=False),
        sa.Column("color", sa.String(16), nullable=False),
        sa.Column("area", sa.String(64), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("expires_at", sa.BigInteger, nullable=False, index=True),
        sa.Column("photo", sa.LargeBinary),
    )
    op.create_table(
        "notice_messages",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("notice_id", sa.String(32), sa.ForeignKey("pet_notices.id"), nullable=False, index=True),
        sa.Column("sender_id", sa.Integer, sa.ForeignKey("pet_owners.id"), nullable=False),
        sa.Column("recipient_id", sa.Integer, sa.ForeignKey("pet_owners.id"), nullable=False),
        sa.Column("body", sa.String(400), nullable=False),
    )
    for table in ("notice_flags", "notice_alerts"):
        fields = [sa.Column("reason", sa.String(32), nullable=False)] if table == "notice_flags" else []
        op.create_table(
            table,
            sa.Column("notice_id", sa.String(32), sa.ForeignKey("pet_notices.id"), primary_key=True),
            sa.Column("owner_id", sa.Integer, sa.ForeignKey("pet_owners.id"), primary_key=True),
            *fields,
        )
    op.create_table(
        "notice_subscriptions",
        sa.Column("owner_id", sa.Integer, sa.ForeignKey("pet_owners.id"), primary_key=True),
        sa.Column("area", sa.String(64), primary_key=True),
    )


def downgrade():
    for table in ("notice_subscriptions", "notice_alerts", "notice_flags", "notice_messages", "pet_notices"):
        op.drop_table(table)
