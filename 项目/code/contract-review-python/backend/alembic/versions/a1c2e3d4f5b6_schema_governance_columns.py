"""PostgreSQL 业务库治理列补丁（idempotent）。

Revision ID: a1c2e3d4f5b6
Revises: 6f5b0fa41a6d
Create Date: 2026-09-28 00:20:00.000000

将 ensure_schema() 中的表结构补列逻辑沉淀为 Alembic migration。
对已存在列安全跳过；并回填关键字段。
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1c2e3d4f5b6"
down_revision: Union[str, None] = "6f5b0fa41a6d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


PATCHES: dict[str, list[tuple[str, str]]] = {
    "vector_documents": [
        ("tenant_id", "VARCHAR(64)"),
        ("category", "VARCHAR(255)"),
        ("chunk_index", "INTEGER"),
        ("updated_at", "TIMESTAMP"),
    ],
    "review_templates": [
        ("report_sections", "TEXT"),
        ("prompt_rules", "TEXT"),
        ("typical_description", "TEXT"),
        ("is_active", "BOOLEAN"),
    ],
    "standard_clauses": [
        ("category", "VARCHAR(255)"),
        ("industry", "VARCHAR(255)"),
        ("content", "TEXT"),
        ("contract_types", "TEXT"),
        ("is_public", "BOOLEAN"),
        ("version", "INTEGER"),
        ("metadata", "TEXT"),
    ],
    "risk_assessments": [
        ("detail_json", "TEXT"),
    ],
    "counterparties": [
        ("credit_code", "VARCHAR(64)"),
        ("legal_person", "VARCHAR(128)"),
        ("risk_tags", "TEXT"),
        ("status", "VARCHAR(32)"),
    ],
    "risk_exceptions": [
        ("decided_by", "INTEGER"),
        ("created_by", "INTEGER"),
    ],
    "analysis_jobs": [
        ("attempts", "INTEGER"),
        ("cancel_requested", "BOOLEAN"),
        ("locked_by", "VARCHAR(64)"),
        ("locked_at", "TIMESTAMP"),
    ],
    "contract_versions": [
        ("source_action", "VARCHAR(64)"),
        ("content_text", "TEXT"),
        ("storage_path", "VARCHAR(1024)"),
        ("created_by", "INTEGER"),
    ],
}


def _existing_columns(bind, table: str) -> set[str]:
    inspector = sa.inspect(bind)
    if table not in inspector.get_table_names():
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    for table, columns in PATCHES.items():
        existing = _existing_columns(bind, table)
        if not existing and table not in sa.inspect(bind).get_table_names():
            continue
        for name, col_type in columns:
            if name in existing:
                continue
            if dialect == "postgresql":
                op.execute(sa.text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {col_type}"))
            else:
                op.execute(sa.text(f"ALTER TABLE {table} ADD COLUMN {name} {col_type}"))

    # 回填（失败忽略，适配旧列命名差异）
    backfills = [
        "UPDATE review_templates SET is_active = TRUE WHERE is_active IS NULL",
        "UPDATE standard_clauses SET category = '通用' WHERE category IS NULL",
        "UPDATE vector_documents SET tenant_id = 'default' WHERE tenant_id IS NULL",
        "UPDATE standard_clauses SET content = clause_text WHERE content IS NULL AND clause_text IS NOT NULL",
        "UPDATE risk_assessments SET detail_json = '[]' WHERE detail_json IS NULL",
        "UPDATE counterparties SET credit_code = unified_code WHERE credit_code IS NULL AND unified_code IS NOT NULL",
        "UPDATE counterparties SET legal_person = legal_representative WHERE legal_person IS NULL AND legal_representative IS NOT NULL",
        "UPDATE risk_exceptions SET created_by = applicant_user_id WHERE created_by IS NULL AND applicant_user_id IS NOT NULL",
        "UPDATE risk_exceptions SET decided_by = approver_user_id WHERE decided_by IS NULL AND approver_user_id IS NOT NULL",
    ]
    for sql in backfills:
        try:
            op.execute(sa.text(sql))
        except Exception:
            pass


def downgrade() -> None:
    # 治理列不自动 drop，避免破坏已有 PostgreSQL 业务库数据
    pass


