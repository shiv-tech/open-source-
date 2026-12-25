"""Support sparse, tenant-wide anomaly history with an ordered partial index."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    flagged = sa.text("explanation IS NOT NULL")
    op.create_index(
        "ix_anomaly_time",
        "measurements",
        ["org_id", "timestamp", "event_id"],
        sqlite_where=flagged,
        postgresql_where=flagged,
    )


def downgrade() -> None:
    op.drop_index("ix_anomaly_time", table_name="measurements")
