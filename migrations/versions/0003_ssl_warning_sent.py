"""Track TLS expiry alert state.

Revision ID: 0003_ssl_warning_sent
Revises: 0002_expected_dns_value
"""

import sqlalchemy as sa
from alembic import op

revision = "0003_ssl_warning_sent"
down_revision = "0002_expected_dns_value"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "monitors",
        sa.Column("ssl_warning_sent", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade():
    op.drop_column("monitors", "ssl_warning_sent")
