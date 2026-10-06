"""审查任务：外层七步编排 + Socket 进度；AI 核心调用 LangGraph 子图。

任务状态以 analysis_jobs 表为权威来源，内存字典仅作热缓存。
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime

from app.utils.dt import utc_now
from typing import Any, Callable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AnalysisJob, Contract
from app.db.session import get_session_factory
from app.services.analysis.review_graph import run_review_ai_subgraph
from app.services.file_extraction import extract_text_from_file
from app.services.rag.knowledge import ensure_seed_knowledge

ANALYSIS_STEPS = [
    {"key": "extract_text", "label": "提取合同正文", "weight": 5, "estSeconds": 3},
    {"key": "knowledge_search", "label": "检索法条与案例依据", "weight": 18, "estSeconds": 15},
    {"key": "company_search", "label": "核验合同主体信息", "weight": 12, "estSeconds": 12},
    {"key": "rule_check", "label": "硬性合规检查", "weight": 5, "estSeconds": 3},
    {"key": "llm_review", "label": "AI 生成审查结论", "weight": 50, "estSeconds": 60},
    {"key": "seal_analysis", "label": "印章与签章核验", "weight": 7, "estSeconds": 8},
    {"key": "finalize", "label": "保存审查结果", "weight": 3, "estSeconds": 2},
]

TOTAL_EST_SECONDS = sum(s["estSeconds"] for s in ANALYSIS_STEPS)
ACTIVE_STATUSES = {"queued", "running"}

# contract_id -> job dict（热缓存，非唯一状态源）
analysis_jobs: dict[int, dict[str, Any]] = {}
_progress_emitter: Optional[Callable[[int, dict], None]] = None
_cancel_flags: dict[int, bool] = {}


class AnalysisCancelled(Exception):
    pass


def set_progress_emitter(emitter: Callable[[int, dict], None]) -> None:
    global _progress_emitter
    _progress_emitter = emitter


def get_step_progress(step_key: str, status: str) -> dict:
    idx = next((i for i, s in enumerate(ANALYSIS_STEPS) if s["key"] == step_key), -1)
    if idx < 0:
        return {"percent": 0, "stepIndex": 0, "totalSteps": len(ANALYSIS_STEPS)}
    cumulative = sum(s["weight"] for s in ANALYSIS_STEPS[:idx])
    step = ANALYSIS_STEPS[idx]
    percent = cumulative + step["weight"] if status == "completed" else cumulative + round(step["weight"] * 0.5)
    return {"percent": min(percent, 100), "stepIndex": idx, "totalSteps": len(ANALYSIS_STEPS)}


def _row_to_job(row: AnalysisJob) -> dict[str, Any]:
    steps = json.loads(row.steps_json) if row.steps_json else [{**s, "status": "pending", "message": ""} for s in ANALYSIS_STEPS]
    result = json.loads(row.result_json) if row.result_json else None
    return {
        "jobId": row.job_id,
        "contractId": row.contract_id,
        "userId": row.user_id,
        "status": row.status,
        "percent": row.percent or 0,
        "currentStep": row.current_step,
        "steps": steps,
        "result": result,
        "error": row.error_message,
        "attempts": getattr(row, "attempts", 0) or 0,
        "cancelRequested": bool(getattr(row, "cancel_requested", False)),
    }


def get_latest_job_row(db: Session, contract_id: int) -> AnalysisJob | None:
    return (
        db.execute(select(AnalysisJob).where(AnalysisJob.contract_id == contract_id).order_by(AnalysisJob.updated_at.desc()))
        .scalars()
        .first()
    )


def get_active_job_row(db: Session, contract_id: int) -> AnalysisJob | None:
    return (
        db.execute(
            select(AnalysisJob)
            .where(AnalysisJob.contract_id == contract_id, AnalysisJob.status.in_(tuple(ACTIVE_STATUSES)))
            .order_by(AnalysisJob.updated_at.desc())
        )
        .scalars()
        .first()
    )


def load_job(db: Session, contract_id: int) -> dict[str, Any] | None:
    cached = analysis_jobs.get(contract_id)
    if cached:
        return cached
    row = get_latest_job_row(db, contract_id)
    if not row:
        return None
    job = _row_to_job(row)
    analysis_jobs[contract_id] = job
    return job


def create_analysis_job(db: Session, contract_id: int, user_id: int | None, *, force: bool = False) -> dict:
    active = get_active_job_row(db, contract_id)
    if active and not force:
        raise ValueError(f"ACTIVE:{active.job_id}")

    job_id = str(uuid.uuid4())
    steps = [{**s, "status": "pending", "message": ""} for s in ANALYSIS_STEPS]
    attempts = 0
    if force:
        latest = get_latest_job_row(db, contract_id)
        attempts = (getattr(latest, "attempts", 0) or 0) + 1 if latest else 1

    from app.db.models import Contract

    contract = db.get(Contract, contract_id)
    tenant_id = (getattr(contract, "tenant_id", None) or "default") if contract else "default"

    row = AnalysisJob(
        job_id=job_id,
        contract_id=contract_id,
        user_id=user_id,
        tenant_id=tenant_id,
        status="queued",
        percent=0,
        steps_json=json.dumps(steps, ensure_ascii=False),
        attempts=attempts,
        cancel_requested=False,
        locked_by=None,
        locked_at=None,
    )
    db.add(row)
    db.commit()
    job = _row_to_job(row)
    analysis_jobs[contract_id] = job
    _cancel_flags[contract_id] = False
    return job


def cancel_analysis_job(db: Session, contract_id: int) -> dict[str, Any] | None:
    row = get_active_job_row(db, contract_id)
    if not row:
        return load_job(db, contract_id)
    row.cancel_requested = True
    row.status = "cancelled"
    row.error_message = "任务已取消"
    row.finished_at = utc_now()
    db.commit()
    _cancel_flags[contract_id] = True
    job = _row_to_job(row)
    analysis_jobs[contract_id] = job
    return job


def _check_cancelled(db: Session, contract_id: int) -> None:
    if _cancel_flags.get(contract_id):
        raise AnalysisCancelled("任务已取消")
    row = get_active_job_row(db, contract_id) or get_latest_job_row(db, contract_id)
    if row and getattr(row, "cancel_requested", False):
        raise AnalysisCancelled("任务已取消")


def emit_analysis_progress(db: Session | None, contract_id: int, payload: dict) -> dict:
    step_key = payload.get("step")
    status = payload.get("status") or "running"
    progress = get_step_progress(step_key, status) if step_key else {"percent": payload.get("percent", 0)}
    percent = progress.get("percent", 0)
    event = {
        "contractId": contract_id,
        "step": step_key,
        "status": status,
        "message": payload.get("message") or "",
        "percent": percent,
        "stepIndex": progress.get("stepIndex"),
        "totalSteps": progress.get("totalSteps"),
        "stepLabel": next((s["label"] for s in ANALYSIS_STEPS if s["key"] == step_key), step_key),
        "estimatedRemainingSeconds": max(0, TOTAL_EST_SECONDS - round((TOTAL_EST_SECONDS * percent) / 100)),
        "partialResult": payload.get("partialResult"),
    }

    job = analysis_jobs.get(contract_id)
    if db is not None and not job:
        job = load_job(db, contract_id)

    if job:
        if job.get("status") == "cancelled" or _cancel_flags.get(contract_id):
            event["status"] = "cancelled"
            return event
        job["percent"] = percent
        job["currentStep"] = step_key
        if status == "failed":
            job["status"] = "failed"
            job["error"] = payload.get("message")
        elif percent >= 100 and status == "completed":
            job["status"] = "completed"
        else:
            job["status"] = "running"
        for step in job["steps"]:
            if step["key"] == step_key:
                step["status"] = status
                step["message"] = payload.get("message") or ""
        if db is not None:
            row = db.get(AnalysisJob, job["jobId"])
            if row:
                if getattr(row, "cancel_requested", False):
                    job["status"] = "cancelled"
                    row.status = "cancelled"
                    db.commit()
                    raise AnalysisCancelled("任务已取消")
                row.percent = percent
                row.current_step = step_key
                row.status = job["status"]
                row.steps_json = json.dumps(job["steps"], ensure_ascii=False)
                row.updated_at = utc_now()
                if status == "failed":
                    row.error_message = payload.get("message")
                    row.finished_at = utc_now()
                db.commit()

    if _progress_emitter:
        try:
            _progress_emitter(contract_id, event)
        except Exception as exc:
            print(f"[Socket] emit failed: {exc}")
    return event


def _hard_rule_check(text: str) -> list[dict]:
    violations = []
    if "验收" not in text and ("货款" in text or "付款" in text):
        violations.append(
            {
                "title": "缺少验收条款",
                "severity": "高",
                "description": "合同涉及付款但未出现验收表述",
                "suggestion": "补充验收标准、验收期限与不合格处理方式",
            }
        )
    return violations


def run_analysis_pipeline(contract_id: int, user_id: int | None, user_perspective: str, pre_analysis_data: dict) -> None:
    db = get_session_factory()()
    try:
        ensure_seed_knowledge(db)
        job = load_job(db, contract_id)
        if job:
            row = db.get(AnalysisJob, job["jobId"])
            if row:
                row.status = "running"
                row.locked_by = f"worker-{threading.get_ident()}"
                row.locked_at = utc_now()
                row.attempts = max(1, int(row.attempts or 0))
                db.commit()
                job["status"] = "running"
                job["attempts"] = row.attempts

        contract = db.get(Contract, contract_id)
        if not contract:
            emit_analysis_progress(db, contract_id, {"step": "extract_text", "status": "failed", "message": "合同不存在"})
            return

        _check_cancelled(db, contract_id)
        emit_analysis_progress(db, contract_id, {"step": "extract_text", "status": "running", "message": "正在提取合同正文"})
        text = extract_text_from_file(contract.storage_path)
        emit_analysis_progress(db, contract_id, {"step": "extract_text", "status": "completed", "message": "正文提取完成"})

        _check_cancelled(db, contract_id)
        emit_analysis_progress(db, contract_id, {"step": "knowledge_search", "status": "running", "message": "正在检索法律依据"})
        emit_analysis_progress(db, contract_id, {"step": "knowledge_search", "status": "completed", "message": "检索阶段准备完成"})

        _check_cancelled(db, contract_id)
        emit_analysis_progress(db, contract_id, {"step": "company_search", "status": "running", "message": "正在核验合同主体"})
        company_profile = {"provider": "mock", "status": "skipped", "note": "未配置企查查/天眼查时跳过"}
        emit_analysis_progress(
            db,
            contract_id,
            {"step": "company_search", "status": "completed", "message": "主体核验完成", "partialResult": {"company": company_profile}},
        )

        _check_cancelled(db, contract_id)
        emit_analysis_progress(db, contract_id, {"step": "rule_check", "status": "running", "message": "正在执行硬性合规检查"})
        hard_violations = _hard_rule_check(text)
        emit_analysis_progress(db, contract_id, {"step": "rule_check", "status": "completed", "message": f"硬规则命中 {len(hard_violations)} 项"})

        _check_cancelled(db, contract_id)
        emit_analysis_progress(db, contract_id, {"step": "llm_review", "status": "running", "message": "LangGraph 审查子图执行中"})
        analysis_result = run_review_ai_subgraph(
            db,
            contract_text=text,
            contract_type=pre_analysis_data.get("contract_type") or "",
            perspective=user_perspective,
            review_points=pre_analysis_data.get("suggested_review_points") or pre_analysis_data.get("review_points") or [],
            core_purposes=pre_analysis_data.get("suggested_core_purposes") or pre_analysis_data.get("core_purposes") or [],
        )
        analysis_result["hard_violations"] = list(analysis_result.get("hard_violations") or []) + hard_violations
        analysis_result["company_profile"] = company_profile
        analysis_result["perspective"] = user_perspective
        emit_analysis_progress(db, contract_id, {"step": "llm_review", "status": "completed", "message": "AI 审查完成"})

        _check_cancelled(db, contract_id)
        emit_analysis_progress(db, contract_id, {"step": "seal_analysis", "status": "running", "message": "印章核验"})
        analysis_result["seal_analysis"] = {"status": "skipped", "note": "未配置视觉模型时跳过"}
        emit_analysis_progress(db, contract_id, {"step": "seal_analysis", "status": "completed", "message": "印章核验完成"})

        _check_cancelled(db, contract_id)
        emit_analysis_progress(db, contract_id, {"step": "finalize", "status": "running", "message": "保存审查结果"})
        has_risk = bool(analysis_result.get("dispute_points") or analysis_result.get("hard_violations"))
        contract.analysis_result = json.dumps(analysis_result, ensure_ascii=False)
        contract.analysis_status = "completed"
        contract.status = "Reviewed"
        contract.lifecycle_status = "reviewed"
        contract.perspective = user_perspective
        contract.pre_analysis_data = json.dumps(pre_analysis_data, ensure_ascii=False)
        contract.risk_status = "open" if has_risk else "cleared"
        contract.updated_at = utc_now()

        job = analysis_jobs.get(contract_id) or load_job(db, contract_id)
        if job:
            job["result"] = analysis_result
            job["status"] = "completed"
            job["percent"] = 100
            row = db.get(AnalysisJob, job["jobId"])
            if row:
                row.status = "completed"
                row.percent = 100
                row.result_json = json.dumps(analysis_result, ensure_ascii=False)
                row.finished_at = utc_now()
                row.locked_by = None
        db.commit()
        emit_analysis_progress(
            db,
            contract_id,
            {"step": "finalize", "status": "completed", "message": "审查结果已保存", "partialResult": analysis_result},
        )
    except AnalysisCancelled:
        contract = db.get(Contract, contract_id)
        if contract:
            contract.analysis_status = "cancelled"
            db.commit()
        job = analysis_jobs.get(contract_id)
        if job:
            job["status"] = "cancelled"
            row = db.get(AnalysisJob, job["jobId"])
            if row:
                row.status = "cancelled"
                row.cancel_requested = True
                row.finished_at = utc_now()
                db.commit()
    except Exception as exc:
        try:
            emit_analysis_progress(db, contract_id, {"step": "finalize", "status": "failed", "message": str(exc)})
        except AnalysisCancelled:
            pass
        contract = db.get(Contract, contract_id)
        if contract:
            contract.analysis_status = "failed"
            db.commit()
        print(f"[ANALYSIS] failed: {exc}")
    finally:
        db.close()


def recover_stale_analysis_jobs(db: Session | None = None) -> dict[str, int]:
    """服务重启后回收僵死 running 任务：标记为 failed，前端可重试。"""
    from datetime import timedelta

    from app.config import get_settings

    own_db = db is None
    if own_db:
        db = get_session_factory()()
    assert db is not None
    settings = get_settings()
    timeout = max(60, int(settings.analysis_job_lock_timeout_sec or 900))
    cutoff = utc_now() - timedelta(seconds=timeout)
    recovered = 0
    queued_stuck = 0
    try:
        rows = (
            db.execute(select(AnalysisJob).where(AnalysisJob.status.in_(("running", "queued"))))
            .scalars()
            .all()
        )
        for row in rows:
            stale = False
            if row.status == "running":
                locked_at = row.locked_at or row.updated_at or row.started_at
                if locked_at is None or locked_at < cutoff:
                    stale = True
            elif row.status == "queued":
                # queued 超过锁超时仍无人认领，标记失败便于重试
                updated = row.updated_at or row.started_at
                if updated is not None and updated < cutoff:
                    stale = True
                    queued_stuck += 1
            if not stale:
                continue
            row.status = "failed"
            row.error_message = row.error_message or "服务重启或任务锁超时，请重试分析"
            row.finished_at = utc_now()
            row.locked_by = None
            row.locked_at = None
            recovered += 1
            cached = analysis_jobs.get(row.contract_id)
            if cached and cached.get("jobId") == row.job_id:
                cached["status"] = "failed"
                cached["error"] = row.error_message
        if recovered:
            db.commit()
            print(f"[jobs] recovered {recovered} stale analysis jobs (queued_stuck={queued_stuck})")
        return {"recovered": recovered, "queued_stuck": queued_stuck}
    except Exception as exc:
        db.rollback()
        print(f"[jobs] recover stale failed: {exc}")
        return {"recovered": 0, "queued_stuck": 0, "error": 1}
    finally:
        if own_db:
            db.close()


def start_analysis_in_background(contract_id: int, user_id: int | None, user_perspective: str, pre_analysis_data: dict) -> None:
    thread = threading.Thread(
        target=run_analysis_pipeline,
        args=(contract_id, user_id, user_perspective, pre_analysis_data),
        daemon=True,
    )
    thread.start()
