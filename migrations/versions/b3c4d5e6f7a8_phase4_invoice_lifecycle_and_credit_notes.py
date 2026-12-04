"""Add invoice_type, parent_invoice_id, and migrate existing invoice statuses

Revision ID: b3c4d5e6f7a8
Revises: a2b3c4d5e6f7
Create Date: 2026-11-27 01:20:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = 'b3c4d5e6f7a8'
down_revision = 'a2b3c4d5e6f7'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('invoice_type', sa.String(length=20), nullable=False, server_default='Standard')
        )
        batch_op.add_column(
            sa.Column('parent_invoice_id', sa.Integer(), nullable=True)
        )
        batch_op.create_foreign_key(
            'fk_invoices_parent_invoice_id',
            'invoices',
            ['parent_invoice_id'],
            ['id'],
        )

    # Data migration for existing invoices
    op.execute("UPDATE invoices SET status = 'Void' WHERE is_void = TRUE")
    op.execute("UPDATE invoices SET status = 'Issued' WHERE status = 'Unpaid' AND (is_void = FALSE OR is_void IS NULL)")


def downgrade():
    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.drop_constraint('fk_invoices_parent_invoice_id', type_='foreignkey')
        batch_op.drop_column('parent_invoice_id')
        batch_op.drop_column('invoice_type')
