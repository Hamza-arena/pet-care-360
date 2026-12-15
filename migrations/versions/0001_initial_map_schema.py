"""Initial standalone map schema.

Revision ID: 0001_initial_map_schema
Revises:
"""
from alembic import op
import sqlalchemy as sa


revision = "0001_initial_map_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "admin_users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(length=80), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username"),
    )
    op.create_index("ix_admin_users_username", "admin_users", ["username"], unique=False)
    op.create_index("ix_admin_users_is_active", "admin_users", ["is_active"], unique=False)

    op.create_table(
        "place_types",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=50), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key"),
    )
    op.create_index("ix_place_types_key", "place_types", ["key"], unique=False)
    op.create_index("ix_place_types_is_active", "place_types", ["is_active"], unique=False)

    op.create_table(
        "places",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("place_type_id", sa.Integer(), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("address", sa.String(length=240), nullable=True),
        sa.Column("city", sa.String(length=100), nullable=True),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("whatsapp", sa.String(length=32), nullable=True),
        sa.Column("booking_url", sa.String(length=500), nullable=True),
        sa.Column("opening_hours", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("is_public", sa.Boolean(), nullable=False),
        sa.Column("bookable", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("latitude IS NULL OR latitude >= -90 AND latitude <= 90", name="ck_places_latitude_range"),
        sa.CheckConstraint("longitude IS NULL OR longitude >= -180 AND longitude <= 180", name="ck_places_longitude_range"),
        sa.ForeignKeyConstraint(["place_type_id"], ["place_types.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_places_place_type_id", "places", ["place_type_id"], unique=False)
    op.create_index("ix_places_is_active", "places", ["is_active"], unique=False)
    op.create_index("ix_places_is_public", "places", ["is_public"], unique=False)
    op.create_index("ix_places_coordinates", "places", ["latitude", "longitude"], unique=False)
    op.create_index("ix_places_visibility", "places", ["is_active", "is_public"], unique=False)


def downgrade():
    op.drop_index("ix_places_visibility", table_name="places")
    op.drop_index("ix_places_coordinates", table_name="places")
    op.drop_index("ix_places_is_public", table_name="places")
    op.drop_index("ix_places_is_active", table_name="places")
    op.drop_index("ix_places_place_type_id", table_name="places")
    op.drop_table("places")
    op.drop_index("ix_place_types_is_active", table_name="place_types")
    op.drop_index("ix_place_types_key", table_name="place_types")
    op.drop_table("place_types")
    op.drop_index("ix_admin_users_is_active", table_name="admin_users")
    op.drop_index("ix_admin_users_username", table_name="admin_users")
    op.drop_table("admin_users")
