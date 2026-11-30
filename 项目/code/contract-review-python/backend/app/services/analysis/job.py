"""审查任务编排。

进度步骤与真实计算一致：提取正文、检索依据、规则检查、分段审查、落库。
API 默认只把任务写入 analysis_jobs；独立 worker 领取执行。
"""

from __future__ import annotations

import json
import os
import uuid

from app.utils.dt import utc_now
from typing import Any, Callable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AnalysisJob, Contract
from app.db.session import get_session_factory
from app.services.analysis.review_graph import run_review_ai_subgraph
from app.services.file_extraction import extract_text_from_file
from app.services.rag.knowledge import ensure_seed_knowledge, get_relevant_knowledge

ANALYSIS_STEPS = [
    {"key": "extract_text", "label": "提取合同正文", "weight": 10, "estSeconds": 3},
    {"key": "knowledge_search", "label": "检索法条与案例依据", "weight": 20, "estSeconds": 15},
    {"key": "rule_check", "label": "硬性合规检查", "weight": 15, "estSeconds": 4},
    {"key": "llm_review", "label": "按条款生成审查结论", "weight": 50, "estSeconds": 60},
    {"key": "finalize", "label": "保存审查结果", "weight": 5, "estSeconds": 2},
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
    """以数据库行为准，避免 API 进程里的热缓存挡住 worker 写出的进度。"""
    row = get_latest_job_row(db, contract_id)
    if not row:
        return analysis_jobs.get(contract_id)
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
                row.locked_at = utc_now()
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


def structural_rule_check(text: str) -> list[dict]:
    """对正文做确定性检查。只报告文本里确实能判定的缺口。"""
    body = text or ""
    violations: list[dict] = []
    if any(token in body for token in ("货款", "付款", "价款", "报酬")) and "验收" not in body:
        violations.append(
            {
                "title": "缺少验收条款",
                "severity": "高",
                "description": "合同涉及付款但未出现验收表述",
                "suggestion": "补充验收标准、验收期限与不合格处理方式",
            }
        )
    if not any(token in body for token in ("违约", "违约金", "赔偿")):
        violations.append(
            {
                "title": "缺少违约责任",
                "severity": "高",
                "description": "合同未约定不履行或不适当履行的后果",
                "suggestion": "补充违约金计算方式、赔偿范围和上限",
            }
        )
    if not any(token in body for token in ("争议", "仲裁", "诉讼", "管辖")):
        violations.append(
            {
                "title": "未约定争议解决方式",
                "severity": "中",
                "description": "合同未出现诉讼、仲裁或管辖约定",
                "suggestion": "约定管辖法院或仲裁机构",
            }
        )
    return violations


def _rule_hits_from_engine(db: Session, contract: Contract) -> list[dict]:
    from app.services.risk_engine import evaluate_contract_risks

    report = evaluate_contract_risks(db, tenant_id=contract.tenant_id or "default", contract=contract)
    hits: list[dict] = []
    for item in report.get("items") or []:
        if not item.get("ruleId"):
            continue
        hits.append(
            {
                "title": item.get("name") or "风控规则命中",
                "severity": "高" if item.get("action") == "block" else "中",
                "description": item.get("note") or "",
                "suggestion": "按风控规则处理后再提交审批",
                "ruleId": item.get("ruleId"),
            }
        )
    return hits


def run_analysis_pipeline(
    contract_id: int,
    user_id: int | None,
    user_perspective: str,
    pre_analysis_data: dict | None,
    *,
    worker_id: str | None = None,
) -> None:
    db = get_session_factory()()
    try:
        ensure_seed_knowledge(db)
        job = load_job(db, contract_id)
        if job:
            row = db.get(AnalysisJob, job["jobId"])
            if row and row.request_json:
                try:
                    saved = json.loads(row.request_json) or {}
                except json.JSONDecodeError:
                    saved = {}
                if not user_perspective:
                    user_perspective = str(saved.get("user_perspective") or "")
                if not pre_analysis_data:
                    pre_analysis_data = saved.get("pre_analysis_data") or {}
            if row:
                row.status = "running"
                row.locked_by = worker_id or f"inline-{os.getpid()}"
                row.locked_at = utc_now()
                row.attempts = max(1, int(row.attempts or 0))
                db.commit()
                job["status"] = "running"
                job["attempts"] = row.attempts

        pre_analysis_data = pre_analysis_data or {}
        contract = db.get(Contract, contract_id)
        if not contract:
            emit_analysis_progress(db, contract_id, {"step": "extract_text", "status": "failed", "message": "合同不存在"})
            return
        if not user_perspective:
            user_perspective = contract.perspective or "甲方"

        _check_cancelled(db, contract_id)
        emit_analysis_progress(db, contract_id, {"step": "extract_text", "status": "running", "message": "正在提取合同正文"})
        text = extract_text_from_file(contract.storage_path)
        emit_analysis_progress(
            db,
            contract_id,
            {"step": "extract_text", "status": "completed", "message": f"正文提取完成，共 {len(text)} 字"},
        )

        _check_cancelled(db, contract_id)
        emit_analysis_progress(db, contract_id, {"step": "knowledge_search", "status": "running", "message": "正在检索法律依据"})
        retrieval_text = text[:8000]
        base_evidence = get_relevant_knowledge(
            db,
            {
                "text": retrieval_text,
                "contract_type": pre_analysis_data.get("contract_type") or "",
                "perspective": user_perspective,
                "review_points": pre_analysis_data.get("suggested_review_points") or pre_analysis_data.get("review_points") or [],
                "core_purposes": pre_analysis_data.get("suggested_core_purposes") or pre_analysis_data.get("core_purposes") or [],
            },
            limit=8,
        )
        emit_analysis_progress(
            db,
            contract_id,
            {"step": "knowledge_search", "status": "completed", "message": f"检索到 {len(base_evidence)} 条依据"},
        )

        _check_cancelled(db, contract_id)
        emit_analysis_progress(db, contract_id, {"step": "rule_check", "status": "running", "message": "正在执行硬性合规检查"})
        hard_violations = structural_rule_check(text) + _rule_hits_from_engine(db, contract)
        emit_analysis_progress(
            db,
            contract_id,
            {"step": "rule_check", "status": "completed", "message": f"规则检查命中 {len(hard_violations)} 项"},
        )

        _check_cancelled(db, contract_id)

        def on_chunk(index: int, total: int) -> None:
            _check_cancelled(db, contract_id)
            emit_analysis_progress(
                db,
                contract_id,
                {"step": "llm_review", "status": "running", "message": f"正在审查第 {index + 1}/{total} 段"},
            )

        emit_analysis_progress(db, contract_id, {"step": "llm_review", "status": "running", "message": "开始按条款审查"})
        analysis_result = run_review_ai_subgraph(
            db,
            contract_text=text,
            contract_type=pre_analysis_data.get("contract_type") or "",
            perspective=user_perspective,
            review_points=pre_analysis_data.get("suggested_review_points") or pre_analysis_data.get("review_points") or [],
            core_purposes=pre_analysis_data.get("suggested_core_purposes") or pre_analysis_data.get("core_purposes") or [],
            base_evidence=base_evidence,
            on_chunk=on_chunk,
        )
        analysis_result["hard_violations"] = list(analysis_result.get("hard_violations") or []) + hard_violations
        analysis_result["perspective"] = user_perspective
        analysis_result["evidence_count"] = len(base_evidence)
        chunk_count = int(analysis_result.get("review_chunks") or 1)
        emit_analysis_progress(
            db,
            contract_id,
            {"step": "llm_review", "status": "completed", "message": f"已完成 {chunk_count} 段审查"},
        )

        _check_cancelled(db, contract_id)
        emit_analysis_progress(db, contract_id, {"step": "finalize", "status": "running", "message": "保存审查结果"})
        has_risk = bool(analysis_result.get("dispute_points") or analysis_result.get("hard_violations"))
        contract.analysis_result = json.dumps(analysis_result, ensure_ascii=False)
        contract.analysis_status = "completed"
        contract.status = "Reviewed"
        from app.services.contract_state_machine import validate_contract_action

        transition = validate_contract_action(contract, "mark_reviewed")
        if transition.get("ok"):
            contract.lifecycle_status = transition["target"]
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
                row.locked_at = None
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


def bind_analysis_request(
    db: Session,
    contract_id: int,
    *,
    user_id: int | None,
    user_perspective: str,
    pre_analysis_data: dict | None,
) -> None:
    row = get_active_job_row(db, contract_id)
    if row is None:
        return
    row.request_json = json.dumps(
        {
            "user_id": user_id,
            "user_perspective": user_perspective,
            "pre_analysis_data": pre_analysis_data or {},
        },
        ensure_ascii=False,
    )
    db.commit()


def start_analysis_in_background(contract_id: int, user_id: int | None, user_perspective: str, pre_analysis_data: dict) -> None:
    """写入任务参数。开发/生产只入队；测试或 ANALYSIS_EXECUTOR=inline 时同步执行。"""
    from app.config import get_settings

    db = get_session_factory()()
    try:
        bind_analysis_request(
            db,
            contract_id,
            user_id=user_id,
            user_perspective=user_perspective,
            pre_analysis_data=pre_analysis_data,
        )
    finally:
        db.close()
    if get_settings().analysis_executor_effective == "inline":
        run_analysis_pipeline(contract_id, user_id, user_perspective, pre_analysis_data, worker_id=f"inline-{os.getpid()}")
        return
    print(f"[jobs] contract {contract_id} queued; start python -m app.workers.analysis_worker")
