"""补齐 contract_versions.content_text（PostgreSQL 业务库缺列）。

Revision ID: d4e5f6a7b8c9
Revises: c3e4f5a6b7c8
Create Date: 2026-09-28 01:30:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, None] = "c3e4f5a6b7c8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "contract_versions" not in inspector.get_table_names():
        return
    existing = {c["name"] for c in inspector.get_columns("contract_versions")}
    dialect = bind.dialect.name
    patches = [
        ("content_text", "TEXT"),
        ("source_action", "VARCHAR(64)"),
        ("storage_path", "VARCHAR(1024)"),
        ("created_by", "INTEGER"),
    ]
    for name, col_type in patches:
        if name in existing:
            continue
        if dialect == "postgresql":
            op.execute(sa.text(f"ALTER TABLE contract_versions ADD COLUMN IF NOT EXISTS {name} {col_type}"))
        else:
            op.execute(sa.text(f"ALTER TABLE contract_versions ADD COLUMN {name} {col_type}"))


def downgrade() -> None:
    # 治理列不强制删除，避免破坏已写入数据
    pass


