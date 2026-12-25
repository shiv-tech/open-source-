"""Index the next offline or escalation check without rewriting event history."""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("rule_state", sa.Column("next_check_at", sa.DateTime(timezone=True)))
    # Existing config and state stay authoritative. Schedule one immediate
    # reconciliation of enabled timers without parsing JSON in Python.
    rules = sa.table(
        "alert_rules",
        sa.column("org_id"),
        sa.column("id"),
        sa.column("enabled", sa.Boolean),
        sa.column("config", sa.JSON),
    )
    state = sa.table(
        "rule_state",
        sa.column("org_id"),
        sa.column("rule_id"),
        sa.column("state", sa.JSON),
        sa.column("next_check_at", sa.DateTime(timezone=True)),
    )
    candidate = sa.select(1).where(
        rules.c.org_id == state.c.org_id,
        rules.c.id == state.c.rule_id,
        rules.c.enabled.is_(True),
        sa.or_(
            rules.c.config["kind"].as_string() == "offline",
            state.c.state["open_id"].as_string().is_not(None),
        ),
    )
    op.execute(
        state.update()
        .where(candidate.exists())
        .values(next_check_at=datetime(1970, 1, 1, tzinfo=UTC))
    )
    active = sa.text("next_check_at IS NOT NULL")
    op.create_index(
        "ix_rule_due",
        "rule_state",
        ["org_id", "next_check_at", "rule_id"],
        sqlite_where=active,
        postgresql_where=active,
    )


def downgrade() -> None:
    op.drop_index("ix_rule_due", table_name="rule_state")
    op.drop_column("rule_state", "next_check_at")
