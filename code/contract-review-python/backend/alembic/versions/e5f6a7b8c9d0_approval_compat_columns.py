"""审批表 业务字段治理：补 flow_name / decided_by 等列。

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-09-28 01:40:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PATCHES = {
    "approval_instances": [
        ("flow_name", "VARCHAR(128)"),
    ],
    "approval_tasks": [
        ("decided_by", "INTEGER"),
    ],
}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    dialect = bind.dialect.name
    for table, columns in PATCHES.items():
        if table not in inspector.get_table_names():
            continue
        existing = {c["name"] for c in inspector.get_columns(table)}
        for name, col_type in columns:
            if name in existing:
                continue
            if dialect == "postgresql":
                op.execute(sa.text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {col_type}"))
            else:
                op.execute(sa.text(f"ALTER TABLE {table} ADD COLUMN {name} {col_type}"))


def downgrade() -> None:
    pass

