"""Group existing places without changing the legacy places and place_types tables."""
from alembic import op
import sqlalchemy as sa


revision = "0004_business_directory"
down_revision = "0003_remove_redundant_indexes"
branch_labels = None
depends_on = None


def _link(name, child, child_table, parent, parent_table):
    table = op.create_table(
        name,
        sa.Column(child, sa.Integer, sa.ForeignKey(child_table + ".id"), primary_key=True, autoincrement=False),
        sa.Column(parent, sa.Integer, sa.ForeignKey(parent_table + ".id"), nullable=False),
    )
    op.create_index(f"ix_{name}_{parent}", name, [parent])
    return table


def _backfill(conn, businesses, links):
    places = sa.table("places", sa.column("id", sa.Integer), sa.column("name", sa.String))
    missing = sa.select(places.c.id, places.c.name).where(
        ~sa.exists().where(links.c.place_id == places.c.id)
    ).order_by(places.c.id)
    for place_id, name in conn.execute(missing):
        result = conn.execute(businesses.insert().values(name=name))
        conn.execute(links.insert().values(place_id=place_id, business_id=result.inserted_primary_key[0]))
    if conn.scalar(sa.select(sa.func.count()).select_from(places)) != conn.scalar(
        sa.select(sa.func.count()).select_from(links)
    ):
        raise RuntimeError("Unmatched place and branch counts")


def upgrade():
    if op.get_context().as_sql:
        raise RuntimeError("Run the branch backfill with an online database connection")
    businesses = op.create_table(
        "businesses",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
    )
    for name in ("categories", "services", "species"):
        extra = [sa.Column("is_active", sa.Boolean, nullable=False)] if name == "categories" else []
        op.create_table(
            name,
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("key", sa.String(50), unique=True, nullable=False),
            sa.Column("label", sa.String(100), nullable=False),
            *extra,
        )
    links = _link("business_branches", "place_id", "places", "business_id", "businesses")
    _link("category_types", "place_type_id", "place_types", "category_id", "categories")
    op.create_table(
        "branch_offerings",
        sa.Column("place_id", sa.Integer, sa.ForeignKey("places.id"), primary_key=True),
        sa.Column("service_id", sa.Integer, sa.ForeignKey("services.id"), primary_key=True),
        sa.Column("species_id", sa.Integer, sa.ForeignKey("species.id"), primary_key=True),
    )
    op.create_table(
        "distinct_branches",
        sa.Column("first_id", sa.Integer, sa.ForeignKey("places.id"), primary_key=True),
        sa.Column("second_id", sa.Integer, sa.ForeignKey("places.id"), primary_key=True),
        sa.CheckConstraint("first_id < second_id", name="ck_branch_order"),
    )
    _backfill(op.get_bind(), businesses, links)


def downgrade():
    for name in ("distinct_branches", "branch_offerings", "category_types", "business_branches",
                 "species", "services", "categories", "businesses"):
        op.drop_table(name)
