"""Remember isolated timer faults while keeping the damaged input intact."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("rule_state", sa.Column("timer_fault", sa.String(32)))
    faulty = sa.text("timer_fault IS NOT NULL")
    op.create_index(
        "ix_timer_fault",
        "rule_state",
        ["org_id", "rule_id"],
        sqlite_where=faulty,
        postgresql_where=faulty,
    )


def downgrade() -> None:
    op.drop_index("ix_timer_fault", table_name="rule_state")
    op.drop_column("rule_state", "timer_fault")
