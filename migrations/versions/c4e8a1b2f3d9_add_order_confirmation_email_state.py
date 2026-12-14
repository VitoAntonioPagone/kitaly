"""Add order confirmation email tracking to payment orders.

Revision ID: c4e8a1b2f3d9
Revises: 6d5ef027c9a1
"""
from alembic import op
import sqlalchemy as sa

revision = 'c4e8a1b2f3d9'
down_revision = '6d5ef027c9a1'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('payment_orders', sa.Column('confirmation_email_state', sa.String(length=20), nullable=False, server_default='pending'))
    op.add_column('payment_orders', sa.Column('confirmation_email_sent_at', sa.DateTime(), nullable=True))
    op.add_column('payment_orders', sa.Column('confirmation_email_error', sa.String(length=255), nullable=True))


def downgrade():
    op.drop_column('payment_orders', 'confirmation_email_error')
    op.drop_column('payment_orders', 'confirmation_email_sent_at')
    op.drop_column('payment_orders', 'confirmation_email_state')
