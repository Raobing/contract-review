"""审查任务入队参数。

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-11-30 18:20:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "analysis_jobs" not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns("analysis_jobs")}
    if "request_json" in existing:
        return
    if bind.dialect.name == "postgresql":
        op.execute(sa.text("ALTER TABLE analysis_jobs ADD COLUMN IF NOT EXISTS request_json TEXT"))
    else:
        op.execute(sa.text("ALTER TABLE analysis_jobs ADD COLUMN request_json TEXT"))


def downgrade() -> None:
    pass
