"""Add an expected value for DNS monitors.

Revision ID: 0002_expected_dns_value
Revises: 0001_initial
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_expected_dns_value"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("monitors", sa.Column("expected_value", sa.String(length=255), nullable=True))


def downgrade():
    op.drop_column("monitors", "expected_value")
