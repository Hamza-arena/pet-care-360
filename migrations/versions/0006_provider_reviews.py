"""Business and branch access, proposal history and publication controls."""
from alembic import op
import sqlalchemy as sa

revision = "0006_provider_reviews"
down_revision = "0005_pet_owner_accounts"
branch_labels = None
depends_on = None


def ref(name, target, **kwargs):
    return sa.Column(name, sa.Integer, sa.ForeignKey(target + ".id"), **kwargs)


def upgrade():
    for table, key, parent in (
        ("business_owners", "business_id", "businesses"),
        ("branch_managers", "place_id", "places"),
    ):
        op.create_table(
            table,
            ref(key, parent, primary_key=True, autoincrement=False),
            ref("owner_id", "pet_owners", nullable=False),
        )
        op.create_index(f"ix_{table}_owner_id", table, ["owner_id"])
    op.create_table(
        "branch_staff",
        ref("place_id", "places", primary_key=True),
        ref("owner_id", "pet_owners", primary_key=True),
    )
    op.create_table("branch_suspensions", ref("place_id", "places", primary_key=True, autoincrement=False))
    op.create_table(
        "review_requests",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        ref("owner_id", "pet_owners"),
        ref("place_id", "places"),
        ref("business_id", "businesses"),
        ref("previous_id", "review_requests", unique=True),
        sa.Column("pending_key", sa.String(90), unique=True),
        sa.Column("proposal", sa.JSON, nullable=False),
        sa.Column("original", sa.JSON),
        sa.Column("note", sa.String(1000), nullable=False),
        sa.Column("reason", sa.String(1000)),
        sa.Column("evidence", sa.LargeBinary),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "review_events",
        sa.Column("id", sa.Integer, primary_key=True),
        ref("request_id", "review_requests"),
        ref("place_id", "places"),
        ref("admin_id", "admin_users"),
        ref("owner_id", "pet_owners"),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    for table, columns in (("review_requests", ["status", "owner_id"]),
                           ("review_events", ["request_id", "place_id"])):
        for name in columns:
            op.create_index(f"ix_{table}_{name}", table, [name])


def downgrade():
    for table in ("review_events", "review_requests", "branch_suspensions",
                  "branch_staff", "branch_managers", "business_owners"):
        op.drop_table(table)
