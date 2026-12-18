"""Keep the unique constraints from 0001 and remove duplicate lookup indexes."""

from alembic import op
import sqlalchemy as sa


revision = "0003_remove_redundant_indexes"
down_revision = "0002_geocoder_tables"
branch_labels = None
depends_on = None

LOOKUPS = (
    ("admin_users", "username", "ix_admin_users_username"),
    ("place_types", "key", "ix_place_types_key"),
)


def upgrade():
    # Check both tables before any DDL, including on non-transactional SQLite.
    if not op.get_context().as_sql:
        inspector = sa.inspect(op.get_bind())
        for table, column, index in LOOKUPS:
            constraints = inspector.get_unique_constraints(table)
            if not any(c["column_names"] == [column] for c in constraints):
                raise RuntimeError(f"Missing unique constraint on {table}.{column}")
            indexes = inspector.get_indexes(table)
            if not any(
                i["name"] == index and i["column_names"] == [column] and not i["unique"]
                for i in indexes
            ):
                raise RuntimeError(f"Unexpected schema for {index}")

    for table, _, index in LOOKUPS:
        op.drop_index(index, table_name=table)


def downgrade():
    for table, column, index in LOOKUPS:
        op.create_index(index, table, [column], unique=False)
