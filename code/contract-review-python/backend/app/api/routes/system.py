"""系统运维相关路由。"""

from __future__ import annotations

from datetime import datetime

from app.utils.dt import utc_now
from pathlib import Path

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import Principal, dumps_json, require_permission, require_principal
from app.config import get_settings
from app.db.models import AnalysisJob, Contract, SystemJob, User
from app.db.session import get_db
from app.services.access import require_tenant_row
from app.services.domain_services import build_system_metrics

router = APIRouter(tags=["system"])


@router.get("/system/health")
def health(db: Session = Depends(get_db)):
    from app.config import get_settings
    from app.services.rag.vector_store import get_vector_status

    settings = get_settings()
    checks = {
        "database": "unknown",
        "object_storage": settings.storage_provider or "local",
        "vector_store": "unknown",
    }
    try:
        db.execute(select(func.count()).select_from(User)).scalar_one()
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "error"
    try:
        vs = get_vector_status()
        checks["vector_store"] = vs.get("store") or settings.vector_store
        checks["vector_ready"] = bool(vs.get("ready"))
        checks["vector_documents"] = vs.get("documents")
    except Exception:
        checks["vector_store"] = settings.vector_store
        checks["vector_ready"] = False
    status = "ok" if checks["database"] == "ok" else "degraded"
    if checks["database"] == "ok" and settings.vector_store == "milvus" and not checks.get("vector_ready"):
        status = "degraded"
    return {
        "status": status,
        "service": "contract-review-python",
        "ai": "langchain+langgraph",
        "checks": checks,
    }


@router.get("/system/liveness")
def liveness():
    """进程存活探针：不查外部依赖。"""
    return {"status": "alive", "service": "contract-review-python"}


@router.get("/system/readiness")
def readiness(db: Session = Depends(get_db)):
    """就绪探针：DB 必须可用；Milvus/LLM/Embedding 按配置报告。"""
    from app.services.rag.vector_store import get_vector_status

    settings = get_settings()
    checks: dict = {
        "database": "unknown",
        "vector_store": settings.vector_store,
        "object_storage": settings.storage_provider or "local",
        "llm_configured": bool(settings.llm_api_key),
        "embedding_configured": bool(settings.embedding_api_key or settings.llm_api_key),
        "jwt_auth_enabled": settings.effective_jwt_auth_enabled,
        "allow_llm_mock": settings.allow_llm_mock_effective,
    }
    try:
        db.execute(select(func.count()).select_from(User)).scalar_one()
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = "error"
        checks["database_error"] = str(exc)[:200]
    try:
        vs = get_vector_status()
        checks["vector_ready"] = bool(vs.get("ready"))
        checks["vector_mode"] = vs.get("mode") or vs.get("store")
    except Exception:
        checks["vector_ready"] = False
    ready = checks["database"] == "ok"
    if settings.vector_store == "milvus" and settings.is_production and not checks.get("vector_ready"):
        ready = False
    if settings.is_production and settings.allow_llm_mock_effective:
        checks["mock_warning"] = "production_allow_llm_mock_true"
    return {
        "status": "ready" if ready else "not_ready",
        "service": "contract-review-python",
        "checks": checks,
    }


@router.get("/system/jobs")
def system_jobs(principal: Principal = Depends(require_permission("system:read")), db: Session = Depends(get_db)):
    rows = (
        db.execute(
            select(SystemJob)
            .where(SystemJob.tenant_id == principal.tenant_id)
            .order_by(SystemJob.created_at.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    return {"items": [{"id": r.id, "type": r.type, "status": r.status, "progress": r.progress} for r in rows]}


@router.post("/system/jobs")
def create_job(payload: dict, principal: Principal = Depends(require_permission("system:read")), db: Session = Depends(get_db)):
    row = SystemJob(tenant_id=principal.tenant_id, type=payload.get("type") or "manual", status="queued", payload=dumps_json(payload))
    db.add(row)
    db.commit()
    return {"id": row.id}


@router.post("/system/jobs/{job_id}/retry")
@router.post("/system/jobs/{job_id}/cancel")
def job_action(job_id: int, principal: Principal = Depends(require_permission("system:read")), db: Session = Depends(get_db)):
    row = require_tenant_row(db.get(SystemJob, job_id), principal, entity="system_job")
    row.status = "cancelled"
    db.commit()
    return {"ok": True}


@router.get("/system/migrations/status")
def migrations_status():
    from pathlib import Path

    from alembic.config import Config
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine

    from app.config import get_settings
    from app.db.session import COMPAT_COLUMN_PATCHES, get_engine
    from sqlalchemy import inspect

    settings = get_settings()
    ini = Path(__file__).resolve().parents[3] / "alembic.ini"
    cfg = Config(str(ini))
    script = ScriptDirectory.from_config(cfg)
    head = script.get_current_head()
    engine = create_engine(settings.sqlalchemy_url)
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn)
            current = context.get_current_revision()
    finally:
        engine.dispose()
    status = "up-to-date" if current == head else ("pending" if current else "uninitialized")
    # 历史 PostgreSQL 业务库适配状态：检查关键治理列是否齐全
    missing: list[str] = []
    try:
        insp = inspect(get_engine())
        tables = set(insp.get_table_names())
        for table, columns in COMPAT_COLUMN_PATCHES.items():
            if table not in tables:
                continue
            existing = {c["name"] for c in insp.get_columns(table)}
            for name, _ in columns:
                if name not in existing:
                    missing.append(f"{table}.{name}")
    except Exception as exc:
        missing = [f"check-failed:{exc}"]
    mode = "postgres-schema-managed" if current else "fresh"
    if current == "6f5b0fa41a6d":
        mode = "postgres-baseline-stamped"
    elif current == head:
        mode = "postgres-schema-managed"
    return {
        "status": status,
        "locked": False,
        "current": current,
        "head": head,
        "mode": mode,
        "message": (
            "当前库为 PostgreSQL 版本治理状态，结构变更请使用 Alembic migration；"
            "生产环境禁止依赖启动时自动改表。"
        ),
        "missingCompatColumns": missing,
        "autoCreateSchema": settings.should_auto_create_schema,
        "appEnv": settings.app_env,
        "jwtAuthEnabled": settings.effective_jwt_auth_enabled,
        "allowXUserIdAuth": settings.allow_x_user_id_auth,
        "completed": [{"name": current or "none", "batch": 1, "migration_time": utc_now().isoformat()}],
    }


@router.get("/system/config-check")
def config_check():
    s = get_settings()
    warnings = []
    if not s.has_llm:
        if s.allow_llm_mock_effective:
            warnings.append("LLM_API_KEY 未配置，当前使用本地 mock JSON。")
        else:
            warnings.append("生产环境未配置 LLM_API_KEY，调用将失败（已禁用静默 mock）。")
    if s.is_production and s.cors_origins.strip() == "*":
        warnings.append("生产环境 CORS_ORIGINS=* 不安全，请改为显式白名单。")
    status = "passed" if not warnings else "failed"
    return {
        "status": status if warnings else "passed",
        "stdout": "\n".join(["配置检查完成。", *warnings]) if warnings else "配置检查完成。",
        "stderr": "\n".join(warnings),
        "database": bool(s.database_url),
        "llmConfigured": s.has_llm,
        "allowLlmMock": s.allow_llm_mock_effective,
        "vectorStore": s.vector_store,
        "storageProvider": s.storage_provider,
        "jwtAuthEnabled": s.effective_jwt_auth_enabled,
    }


@router.get("/system/metrics")
def metrics(db: Session = Depends(get_db)):
    return build_system_metrics(db)


@router.post("/system/alerts/evaluate")
def evaluate_alerts():
    return {"alerts": []}


@router.get("/system/alerts")
def list_alerts():
    return {"items": []}


@router.post("/system/alerts/{alert_id}/resolve")
def resolve_alert(alert_id: int):
    return {"resolved": True}


@router.get("/system/storage/objects")
def storage_objects(
    principal: Principal = Depends(require_permission("system:read")),
    db: Session = Depends(get_db),
    limit: int = 100,
):
    size = max(1, min(int(limit or 100), 200))
    rows = (
        db.execute(
            select(Contract)
            .where(Contract.tenant_id == principal.tenant_id)
            .order_by(Contract.updated_at.desc())
            .limit(size)
        )
        .scalars()
        .all()
    )
    return {
        "items": [
            {
                "id": r.id,
                "original_filename": r.original_filename,
                "storage_provider": r.storage_provider,
                "object_bucket": r.object_bucket,
                # 不暴露本地绝对路径
                "object_key": r.object_key or r.document_key,
                "content_type": r.content_type,
                "file_size": r.file_size,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r in rows
        ]
    }


@router.get("/system/storage/objects/{contract_id}/stat")
def storage_stat(
    contract_id: int,
    principal: Principal = Depends(require_permission("system:read")),
    db: Session = Depends(get_db),
):
    row = require_tenant_row(db.get(Contract, contract_id), principal, entity="contract")
    exists = bool(row.storage_path and Path(row.storage_path).exists())
    return {
        "contractId": contract_id,
        "exists": exists,
        "item": {"size": row.file_size or 0, "content_type": row.content_type},
    }


@router.get("/system/storage/objects/{contract_id}/presigned-url")
def storage_url(
    contract_id: int,
    principal: Principal = Depends(require_permission("system:read")),
    db: Session = Depends(get_db),
):
    from app.services.access import sign_document_access

    row = require_tenant_row(db.get(Contract, contract_id), principal, entity="contract")
    if not row.document_key:
        return {"url": f"/api/contracts/{contract_id}"}
    token = sign_document_access(row.document_key, ttl_seconds=600)
    return {"url": f"/api/contracts/file/{row.document_key}?token={token}"}


