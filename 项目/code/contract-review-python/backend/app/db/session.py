from __future__ import annotations

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db.models import Base, ReviewTemplate, Tenant, User

_engine = None
_SessionLocal = None


def get_engine():
    global _engine, _SessionLocal
    if _engine is None:
        settings = get_settings()
        connect_args = {"check_same_thread": False} if settings.sqlalchemy_url.startswith("sqlite") else {}
        _engine = create_engine(settings.sqlalchemy_url, future=True, connect_args=connect_args)
        _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False, future=True)
    return _engine


def get_session_factory():
    get_engine()
    return _SessionLocal


def get_db():
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()


COMPAT_COLUMN_PATCHES: dict[str, list[tuple[str, str]]] = {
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
        ("request_json", "TEXT"),
    ],
    "contract_versions": [
        ("source_action", "VARCHAR(64)"),
        ("content_text", "TEXT"),
        ("storage_path", "VARCHAR(1024)"),
        ("created_by", "INTEGER"),
    ],
    "approval_instances": [
        ("flow_name", "VARCHAR(128)"),
    ],
    "approval_tasks": [
        ("decided_by", "INTEGER"),
    ],
}


def ensure_schema() -> None:
    from app.config import get_settings

    settings = get_settings()
    engine = get_engine()
    if settings.should_auto_create_schema:
        Base.metadata.create_all(bind=engine)
        # 开发/测试：仍可自动补列，方便 SQLite 单测
        _ensure_extra_columns(engine, apply=True)
    else:
        # 生产：依赖 Alembic；启动仅检查缺失列并告警，不再隐式 ALTER
        missing = _ensure_extra_columns(engine, apply=False)
        if missing:
            print(
                "[DB Schema] missing compatible columns "
                f"(run `alembic upgrade head`): {missing}"
            )
    db = get_session_factory()()
    try:
        _seed_defaults(db)
        db.commit()
    finally:
        db.close()


def _ensure_extra_columns(engine, apply: bool = True) -> list[str]:
    """治理列检查/补齐。正式补列应走 Alembic a1c2e3d4f5b6。"""
    from sqlalchemy import inspect, text

    dialect = engine.dialect.name
    inspector = inspect(engine)
    missing: list[str] = []
    patches = COMPAT_COLUMN_PATCHES
    with engine.begin() as conn:
        for table, columns in patches.items():
            if table not in inspector.get_table_names():
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            for name, col_type in columns:
                if name in existing:
                    continue
                missing.append(f"{table}.{name}")
                if not apply:
                    continue
                if dialect == "sqlite":
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {col_type}"))
                else:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {col_type}"))
            if not apply:
                continue
            if table == "review_templates" and "is_active" not in existing:
                try:
                    conn.execute(text("UPDATE review_templates SET is_active = TRUE WHERE is_active IS NULL"))
                except Exception:
                    pass
            if table == "standard_clauses" and "category" not in existing:
                try:
                    conn.execute(text("UPDATE standard_clauses SET category = '通用' WHERE category IS NULL"))
                except Exception:
                    pass
            if table == "vector_documents":
                try:
                    conn.execute(text("UPDATE vector_documents SET tenant_id = 'default' WHERE tenant_id IS NULL"))
                except Exception:
                    pass
            if table == "standard_clauses":
                try:
                    conn.execute(text("UPDATE standard_clauses SET content = clause_text WHERE content IS NULL AND clause_text IS NOT NULL"))
                except Exception:
                    pass
                try:
                    conn.execute(text("UPDATE standard_clauses SET contract_types = applicable_contract_types::text WHERE contract_types IS NULL AND applicable_contract_types IS NOT NULL"))
                except Exception:
                    pass
                try:
                    conn.execute(text("UPDATE standard_clauses SET is_public = (COALESCE(owner_type, 'public') <> 'private') WHERE is_public IS NULL"))
                except Exception:
                    pass
            if table == "risk_assessments":
                try:
                    conn.execute(text("UPDATE risk_assessments SET detail_json = '[]' WHERE detail_json IS NULL"))
                except Exception:
                    pass
            if table == "counterparties":
                try:
                    conn.execute(text("UPDATE counterparties SET credit_code = unified_code WHERE credit_code IS NULL AND unified_code IS NOT NULL"))
                except Exception:
                    pass
                try:
                    conn.execute(text("UPDATE counterparties SET legal_person = legal_representative WHERE legal_person IS NULL AND legal_representative IS NOT NULL"))
                except Exception:
                    pass
                try:
                    conn.execute(text("UPDATE counterparties SET risk_tags = risk_profile::text WHERE risk_tags IS NULL AND risk_profile IS NOT NULL"))
                except Exception:
                    pass
                try:
                    conn.execute(text("UPDATE counterparties SET status = CASE WHEN blacklisted THEN 'blacklisted' ELSE COALESCE(company_status, 'active') END WHERE status IS NULL"))
                except Exception:
                    pass
            if table == "risk_exceptions":
                try:
                    conn.execute(text("UPDATE risk_exceptions SET created_by = applicant_user_id WHERE created_by IS NULL AND applicant_user_id IS NOT NULL"))
                except Exception:
                    pass
                try:
                    conn.execute(text("UPDATE risk_exceptions SET decided_by = approver_user_id WHERE decided_by IS NULL AND approver_user_id IS NOT NULL"))
                except Exception:
                    pass
    return missing


def reset_engine_for_tests(database_url: str) -> None:
    """Allow tests to swap DATABASE_URL without process restart."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None
    get_settings.cache_clear()
    import os

    os.environ["DATABASE_URL"] = database_url
    os.environ["AUTO_CREATE_SCHEMA"] = "true"
    os.environ["APP_ENV"] = "test"
    get_settings.cache_clear()
    ensure_schema()


def _seed_defaults(db: Session) -> None:
    try:
        if not db.get(Tenant, "default"):
            db.add(Tenant(id="default", name="默认租户", status="active", settings="{}"))

        admin = db.execute(select(User).where(User.username == "admin")).scalar_one_or_none()
        if not admin:
            # 本地演示默认账号：admin / admin123。首次登录后可在组织管理中重置。
            from app.api.routes.auth import hash_password

            db.add(
                User(
                    fingerprint_id="account:default:admin",
                    username="admin",
                    display_name="系统管理员",
                    password_hash=hash_password("admin123"),
                    role="admin",
                    status="active",
                    tenant_id="default",
                )
            )

        # 已有 PostgreSQL 业务库时模板多为 jsonb，避免用 Text 强插导致启动失败
        existing_template = db.execute(select(ReviewTemplate.id).limit(1)).scalar_one_or_none()
        if existing_template is None:
            import json

            db.add(
                ReviewTemplate(
                    id="general",
                    tenant_id="default",
                    name="通用合同审查模板",
                    contract_type_keywords=json.dumps(["合同", "协议"], ensure_ascii=False),
                    review_points=json.dumps(["主体资格", "付款条件", "违约责任", "争议解决"], ensure_ascii=False),
                    core_purposes=json.dumps(["识别关键风险", "提出修改建议"], ensure_ascii=False),
                    report_sections=json.dumps([], ensure_ascii=False),
                    prompt_rules=json.dumps([], ensure_ascii=False),
                    typical_description="",
                    is_active=True,
                    is_system=True,
                )
            )
    except Exception as exc:
        print(f"[DB Seed] skip/partial seed: {exc}")
        db.rollback()
        return


