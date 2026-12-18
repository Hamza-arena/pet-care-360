"""Private owner accounts, revocable sessions, pets and branch favorites."""
from alembic import op
import sqlalchemy as sa


revision = "0005_pet_owner_accounts"
down_revision = "0004_business_directory"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "pet_owners",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("username", sa.String(40), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False),
        sa.Column("radius_km", sa.Integer, nullable=False),
        sa.Column("list_view", sa.Boolean, nullable=False),
        sa.CheckConstraint("radius_km IN (5, 10, 20)", name="ck_owner_radius"),
    )
    op.create_table(
        "owner_sessions",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("owner_id", sa.Integer, sa.ForeignKey("pet_owners.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.BigInteger, nullable=False),
    )
    op.create_index("ix_owner_sessions_owner_id", "owner_sessions", ["owner_id"])
    op.create_index("ix_owner_sessions_expires_at", "owner_sessions", ["expires_at"])
    op.create_table(
        "pet_profiles",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("owner_id", sa.Integer, sa.ForeignKey("pet_owners.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("animal", sa.String(100), nullable=False),
        sa.Column("breed", sa.String(100)),
    )
    op.create_index("ix_pet_profiles_owner_id", "pet_profiles", ["owner_id"])
    op.create_table(
        "favorites",
        sa.Column("owner_id", sa.Integer, sa.ForeignKey("pet_owners.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("place_id", sa.Integer, sa.ForeignKey("places.id", ondelete="CASCADE"), primary_key=True),
    )


def downgrade():
    for table in ("favorites", "pet_profiles", "owner_sessions", "pet_owners"):
        op.drop_table(table)
