"""Add geocoder cache and shared rate-limit tables."""

from alembic import op
import sqlalchemy as sa


revision = "0002_geocoder_tables"
down_revision = "0001_initial_map_schema"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "geocoder_cache",
        sa.Column("query_key", sa.String(length=160), nullable=False),
        sa.Column("results_json", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("query_key"),
    )
    op.create_index("ix_geocoder_cache_expires_at", "geocoder_cache", ["expires_at"])
    op.create_table(
        "rate_limit_buckets",
        sa.Column("limiter_key", sa.String(length=100), nullable=False),
        sa.Column("window_started", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("limiter_key"),
    )


def downgrade():
    op.drop_table("rate_limit_buckets")
    op.drop_index("ix_geocoder_cache_expires_at", table_name="geocoder_cache")
    op.drop_table("geocoder_cache")
