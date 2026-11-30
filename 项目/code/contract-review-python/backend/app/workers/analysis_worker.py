"""从 analysis_jobs 领取排队中的审查任务并执行。

启动（在 backend 目录）::

    python -m app.workers.analysis_worker

API 进程不再用线程跑审查。测试环境 ANALYSIS_EXECUTOR=inline 时仍在请求内同步执行。
"""

from __future__ import annotations

import json
import os
import socket
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import AnalysisJob
from app.db.session import get_session_factory
from app.services.analysis.job import run_analysis_pipeline
from app.utils.dt import utc_now


def claim_next_job(db: Session, worker_id: str) -> dict | None:
    """把一条 queued 任务改成 running。PostgreSQL 使用 SKIP LOCKED。"""
    stmt = (
        select(AnalysisJob)
        .where(AnalysisJob.status == "queued")
        .order_by(AnalysisJob.started_at.asc())
        .limit(1)
    )
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)
    row = db.execute(stmt).scalars().first()
    if row is None or row.status != "queued":
        return None
    row.status = "running"
    row.locked_by = worker_id
    row.locked_at = utc_now()
    row.updated_at = utc_now()
    claimed = {
        "job_id": row.job_id,
        "contract_id": row.contract_id,
        "user_id": row.user_id,
        "request_json": row.request_json,
    }
    db.commit()
    return claimed


def run_once(worker_id: str) -> bool:
    db = get_session_factory()()
    try:
        claimed = claim_next_job(db, worker_id)
    finally:
        db.close()
    if not claimed:
        return False
    payload = {}
    if claimed.get("request_json"):
        try:
            payload = json.loads(claimed["request_json"]) or {}
        except json.JSONDecodeError:
            payload = {}
    user_id = payload.get("user_id")
    if user_id is None:
        user_id = claimed.get("user_id")
    run_analysis_pipeline(
        int(claimed["contract_id"]),
        user_id,
        str(payload.get("user_perspective") or ""),
        payload.get("pre_analysis_data") or {},
        worker_id=worker_id,
    )
    return True


def serve_forever() -> None:
    settings = get_settings()
    worker_id = f"worker-{socket.gethostname()}-{os.getpid()}"
    poll = max(0.2, float(settings.analysis_worker_poll_sec or 1))
    print(f"[analysis-worker] {worker_id} polling every {poll}s", flush=True)
    while True:
        try:
            worked = run_once(worker_id)
        except Exception as exc:
            print(f"[analysis-worker] loop error: {exc}", flush=True)
            worked = False
        if not worked:
            time.sleep(poll)


def main() -> None:
    serve_forever()


if __name__ == "__main__":
    main()
