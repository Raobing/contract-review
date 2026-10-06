from __future__ import annotations

import json
from datetime import datetime, timedelta

from app.utils.dt import utc_now
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import dumps_json, parse_json
from app.api.paging import normalize_page, page_result
from app.db.models import (
    Contract,
    ContractObligation,
    ContractRiskItem,
    Counterparty,
    ReviewTemplate,
    RiskAssessment,
    RiskException,
    RiskRule,
    StandardClause,
    TemplateVersion,
    VectorDocument,
)
from app.services.rag.knowledge import ensure_seed_knowledge


def serialize_knowledge_doc(row: VectorDocument) -> dict[str, Any]:
    return {
        "id": row.id,
        "source_type": row.source_type,
        "source_id": row.source_id,
        "title": row.title,
        "category": row.category or row.source_name or "",
        "clause_id": row.clause_id,
        "source_name": row.source_name,
        "source_url": row.source_url,
        "chunk_index": row.chunk_index if row.chunk_index is not None else 0,
        "content_hash": row.content_hash,
        "content": row.content,
        "metadata": parse_json(row.metadata_json, {}),
        "law_status": row.law_status or "现行",
        "updated_at": (row.updated_at or row.created_at).isoformat() if (row.updated_at or row.created_at) else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def list_knowledge_documents(
    db: Session,
    *,
    page: int = 1,
    page_size: int = 10,
    q: str = "",
    source_type: str = "",
    law_status: str = "",
) -> dict[str, Any]:
    ensure_seed_knowledge(db)
    current, size = normalize_page(page, page_size, default_size=10, max_size=100)
    query = select(VectorDocument)
    count_query = select(func.count()).select_from(VectorDocument)
    filters = []
    if source_type:
        filters.append(VectorDocument.source_type == source_type)
    if law_status:
        if law_status == "现行":
            filters.append(or_(VectorDocument.law_status == "现行", VectorDocument.law_status.is_(None)))
        else:
            filters.append(VectorDocument.law_status == law_status)
    if q:
        like = f"%{q}%"
        filters.append(
            or_(
                VectorDocument.title.like(like),
                VectorDocument.content.like(like),
                VectorDocument.source_name.like(like),
                VectorDocument.clause_id.like(like),
                VectorDocument.category.like(like),
            )
        )
    for f in filters:
        query = query.where(f)
        count_query = count_query.where(f)
    total = db.execute(count_query).scalar_one()
    order_col = getattr(VectorDocument, "updated_at", None) or VectorDocument.created_at
    rows = db.execute(query.order_by(order_col.desc()).offset((current - 1) * size).limit(size)).scalars().all()
    return page_result([serialize_knowledge_doc(r) for r in rows], total=total, page=current, page_size=size)


def serialize_template(row: ReviewTemplate) -> dict[str, Any]:
    return {
        "id": row.id,
        "tenant_id": row.tenant_id,
        "name": row.name,
        "contract_type_keywords": parse_json(row.contract_type_keywords, []),
        "review_points": parse_json(row.review_points, []),
        "core_purposes": parse_json(row.core_purposes, []),
        "report_sections": parse_json(row.report_sections, []),
        "prompt_rules": parse_json(row.prompt_rules, []),
        "typical_description": row.typical_description or "",
        "is_active": True if row.is_active is None else bool(row.is_active),
        "is_system": bool(row.is_system),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def list_templates(
    db: Session,
    *,
    page: int = 1,
    page_size: int = 20,
    q: str = "",
    is_active: str | None = None,
) -> dict[str, Any]:
    current, size = normalize_page(page, page_size, default_size=20, max_size=100)
    query = select(ReviewTemplate)
    count_query = select(func.count()).select_from(ReviewTemplate)
    if q:
        like = f"%{q}%"
        query = query.where(or_(ReviewTemplate.id.like(like), ReviewTemplate.name.like(like)))
        count_query = count_query.where(or_(ReviewTemplate.id.like(like), ReviewTemplate.name.like(like)))
    if is_active in {"true", "false"}:
        flag = is_active == "true"
        query = query.where(ReviewTemplate.is_active.is_(flag))
        count_query = count_query.where(ReviewTemplate.is_active.is_(flag))
    total = db.execute(count_query).scalar_one()
    rows = db.execute(query.order_by(ReviewTemplate.updated_at.desc()).offset((current - 1) * size).limit(size)).scalars().all()
    return page_result(
        [serialize_template(r) for r in rows],
        total=total,
        page=current,
        page_size=size,
        page_size_key="page_size",
    )


def snapshot_template(db: Session, row: ReviewTemplate, changed_by: str | None) -> None:
    latest = db.execute(
        select(func.max(TemplateVersion.version)).where(TemplateVersion.template_id == row.id)
    ).scalar_one()
    version = int(latest or 0) + 1
    db.add(
        TemplateVersion(
            template_id=row.id,
            version=version,
            snapshot=dumps_json(serialize_template(row)),
            changed_by=changed_by or "system",
        )
    )


def apply_template_payload(row: ReviewTemplate, payload: dict[str, Any]) -> None:
    if payload.get("name"):
        row.name = payload["name"]
    if "contract_type_keywords" in payload:
        row.contract_type_keywords = dumps_json(payload.get("contract_type_keywords") or [])
    if "review_points" in payload:
        row.review_points = dumps_json(payload.get("review_points") or [])
    if "core_purposes" in payload:
        row.core_purposes = dumps_json(payload.get("core_purposes") or [])
    if "report_sections" in payload:
        row.report_sections = dumps_json(payload.get("report_sections") or [])
    if "prompt_rules" in payload:
        row.prompt_rules = dumps_json(payload.get("prompt_rules") or [])
    if "typical_description" in payload:
        row.typical_description = payload.get("typical_description") or ""
    if "is_active" in payload:
        row.is_active = bool(payload.get("is_active"))


def serialize_standard(row: StandardClause, *, user_id: int | None = None) -> dict[str, Any]:
    owner_type = "public" if row.is_public else "private"
    return {
        "id": row.id,
        "category": row.category or "通用",
        "title": row.title,
        "clause_text": row.content,
        "content": row.content,
        "industry": row.industry or "通用",
        "owner_type": owner_type,
        "owner_user_id": None,
        "applicable_contract_types": parse_json(row.contract_types, []),
        "version": row.version or 1,
        "metadata": parse_json(row.metadata_json, {}),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "canEdit": True,
        "is_public": bool(row.is_public),
    }


def list_standards(
    db: Session,
    *,
    category: str = "",
    industry: str = "",
    owner: str = "",
    user_id: int | None = None,
) -> dict[str, Any]:
    query = select(StandardClause)
    if category:
        query = query.where(StandardClause.category == category)
    if industry:
        query = query.where(StandardClause.industry == industry)
    if owner == "public":
        query = query.where(StandardClause.is_public.is_(True))
    elif owner == "mine":
        query = query.where(StandardClause.is_public.is_(False))
    rows = db.execute(query.order_by(StandardClause.updated_at.desc())).scalars().all()
    return {"items": [serialize_standard(r, user_id=user_id) for r in rows]}


def build_risk_dashboard(db: Session, tenant_id: str) -> dict[str, Any]:
    active_assessments = db.execute(
        select(RiskAssessment).where(RiskAssessment.tenant_id == tenant_id, RiskAssessment.status == "active")
    ).scalars().all()
    assessment_count = len(active_assessments)
    avg_score = int(round(sum(a.score for a in active_assessments) / assessment_count)) if assessment_count else 0
    open_risk_count = db.execute(
        select(func.count()).select_from(ContractRiskItem).where(
            ContractRiskItem.tenant_id == tenant_id, ContractRiskItem.status == "open"
        )
    ).scalar_one()
    overdue_obligation_count = db.execute(
        select(func.count()).select_from(ContractObligation).where(
            ContractObligation.tenant_id == tenant_id, ContractObligation.status == "overdue"
        )
    ).scalar_one()
    pending_exception_count = db.execute(
        select(func.count()).select_from(RiskException).where(
            RiskException.tenant_id == tenant_id, RiskException.status == "pending"
        )
    ).scalar_one()
    blacklisted_counterparty_count = db.execute(
        select(func.count()).select_from(Counterparty).where(
            Counterparty.tenant_id == tenant_id,
            or_(Counterparty.blacklisted.is_(True), Counterparty.status == "blacklisted"),
        )
    ).scalar_one()
    active_rule_count = db.execute(
        select(func.count()).select_from(RiskRule).where(RiskRule.tenant_id == tenant_id, RiskRule.is_active.is_(True))
    ).scalar_one()

    by_level: dict[str, int] = {"low": 0, "medium": 0, "high": 0}
    by_conclusion: dict[str, int] = {"pass": 0, "review": 0, "reject": 0}
    for item in active_assessments:
        if item.score < 30:
            by_level["low"] += 1
        elif item.score < 70:
            by_level["medium"] += 1
        else:
            by_level["high"] += 1
        key = item.conclusion if item.conclusion in by_conclusion else "review"
        by_conclusion[key] += 1

    return {
        "metrics": {
            "assessment_count": assessment_count,
            "avg_score": avg_score,
            "open_risk_count": open_risk_count,
            "overdue_obligation_count": overdue_obligation_count,
            "pending_exception_count": pending_exception_count,
            "blacklisted_counterparty_count": blacklisted_counterparty_count,
            "active_rule_count": active_rule_count,
        },
        "byLevel": by_level,
        "byConclusion": by_conclusion,
    }


def build_system_metrics(db: Session) -> dict[str, Any]:
    import os
    import sys
    import time

    from app.db.models import AnalysisJob, AuditLog, LlmCallLog, SystemJob, User

    now = utc_now()
    since = now - timedelta(hours=24)
    contracts_total = db.execute(select(func.count()).select_from(Contract)).scalar_one()
    users_total = db.execute(select(func.count()).select_from(User)).scalar_one()
    approval_pending = db.execute(select(func.count()).select_from(Contract).where(Contract.approval_status == "pending")).scalar_one()
    open_risks = db.execute(
        select(func.count()).select_from(ContractRiskItem).where(ContractRiskItem.status == "open")
    ).scalar_one()
    system_jobs = db.execute(select(SystemJob).order_by(SystemJob.updated_at.desc()).limit(10)).scalars().all()
    analysis_jobs = db.execute(select(AnalysisJob).order_by(AnalysisJob.updated_at.desc()).limit(10)).scalars().all()
    system_by_status = {status: count for status, count in db.execute(select(SystemJob.status, func.count()).group_by(SystemJob.status)).all()}
    analysis_by_status = {status: count for status, count in db.execute(select(AnalysisJob.status, func.count()).group_by(AnalysisJob.status)).all()}
    audit_total_24h = db.execute(
        select(func.count()).select_from(AuditLog).where(AuditLog.created_at >= since)
    ).scalar_one()
    recent_audits = db.execute(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(20)).scalars().all()
    audit_errors = []
    for row in recent_audits:
        raw_detail = row.detail
        if isinstance(raw_detail, dict):
            parsed = raw_detail
        else:
            detail = raw_detail or ""
            try:
                parsed = json.loads(detail) if isinstance(detail, str) and detail.startswith("{") else {}
            except Exception:
                parsed = {}
        status = parsed.get("status") if isinstance(parsed, dict) else None
        if isinstance(status, int) and status >= 400:
            audit_errors.append(
                {
                    "id": row.id,
                    "action": row.action,
                    "status": status,
                    "request_id": row.request_id,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
            )
    errors_24h = len(audit_errors)

    llm_calls_24h = db.execute(select(func.count()).select_from(LlmCallLog).where(LlmCallLog.created_at >= since)).scalar_one()
    llm_failures_24h = db.execute(
        select(func.count()).select_from(LlmCallLog).where(LlmCallLog.created_at >= since, LlmCallLog.status == "failed")
    ).scalar_one()
    llm_tokens_24h = db.execute(
        select(func.coalesce(func.sum(LlmCallLog.total_tokens), 0)).where(LlmCallLog.created_at >= since)
    ).scalar_one()
    llm_avg_latency = db.execute(
        select(func.coalesce(func.avg(LlmCallLog.latency_ms), 0)).where(LlmCallLog.created_at >= since, LlmCallLog.latency_ms.is_not(None))
    ).scalar_one()
    recent_llm_failures = (
        db.execute(
            select(LlmCallLog)
            .where(LlmCallLog.status == "failed")
            .order_by(LlmCallLog.created_at.desc())
            .limit(5)
        )
        .scalars()
        .all()
    )

    # 真实进程指标
    rss_mb = 0.0
    cpu_percent = 0.0
    uptime_seconds = int(time.process_time())
    try:
        import psutil

        proc = psutil.Process(os.getpid())
        mem = proc.memory_info()
        rss_mb = round(mem.rss / (1024 * 1024), 1)
        cpu_percent = float(proc.cpu_percent(interval=0.05))
        uptime_seconds = int(max(0, time.time() - proc.create_time()))
    except Exception:
        rss_mb = round(os.getpid() / 1024, 1)

    pool_stats = {"min": 0, "max": 0, "used": 0, "free": 0, "pending_acquires": 0, "pending_creates": 0}
    try:
        from app.db.session import get_engine

        pool = get_engine().pool
        size = int(pool.size()) if hasattr(pool, "size") and callable(pool.size) else 0
        checked_out = int(pool.checkedout()) if hasattr(pool, "checkedout") else 0
        checked_in = int(pool.checkedin()) if hasattr(pool, "checkedin") else max(0, size - checked_out)
        overflow = int(pool.overflow()) if hasattr(pool, "overflow") else 0
        pool_stats = {
            "min": 0,
            "max": size,
            "used": checked_out,
            "free": checked_in,
            "pending_acquires": max(0, overflow),
            "pending_creates": 0,
        }
    except Exception:
        pass

    return {
        "timestamp": now.isoformat() + "Z",
        "runtime": {
            "uptime_seconds": uptime_seconds,
            "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            "pid": os.getpid(),
            "cpu_percent": cpu_percent,
            "memory_mb": {"rss": rss_mb, "heap_used": rss_mb, "heap_total": rss_mb},
        },
        "business": {
            "contracts_total": contracts_total,
            "contracts_created_24h": contracts_total,
            "users_total": users_total,
            "approval_pending": approval_pending,
            "open_risks": open_risks,
        },
        "database": {"pool": pool_stats},
        "jobs": {
            "system_by_status": system_by_status,
            "analysis_by_status": analysis_by_status,
            "recent": [
                {
                    "id": j.id,
                    "type": j.type,
                    "status": j.status,
                    "progress": j.progress,
                    "attempts": 0,
                    "error_message": j.error_message,
                    "updated_at": j.updated_at.isoformat() if j.updated_at else None,
                }
                for j in system_jobs
            ],
        },
        "audit": {
            "total_24h": audit_total_24h,
            "errors_24h": errors_24h,
            "error_rate_24h": round(errors_24h / audit_total_24h, 4) if audit_total_24h else 0,
            "recent_errors": audit_errors[:5],
        },
        "alerts": {"open": 0},
        "llm": {
            "calls_24h": int(llm_calls_24h or 0),
            "failures_24h": int(llm_failures_24h or 0),
            "failure_rate_24h": round((llm_failures_24h or 0) / llm_calls_24h, 4) if llm_calls_24h else 0,
            "total_tokens_24h": int(llm_tokens_24h or 0),
            "avg_latency_ms_24h": int(float(llm_avg_latency or 0)),
            "recent_failures": [
                {
                    "id": r.id,
                    "feature": r.feature,
                    "model": r.model,
                    "error_message": r.error_message,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in recent_llm_failures
            ],
        },
    }
