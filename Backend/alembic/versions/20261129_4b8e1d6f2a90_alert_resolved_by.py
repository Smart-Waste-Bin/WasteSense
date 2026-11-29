"""alert resolved_by (ALR-02 API)

Revision ID: 4b8e1d6f2a90
Revises: 9c41d7e2b5a6
Create Date: 2026-11-29 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4b8e1d6f2a90"
down_revision: str | None = "9c41d7e2b5a6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "alerts",
        sa.Column("resolved_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("alerts", "resolved_by")
