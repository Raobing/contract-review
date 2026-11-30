"""迭代 7：LLM 日志、生产禁用 mock、僵死任务回收。"""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest

TEST_DB = Path(__file__).resolve().parent / "test_iter7_llm.db"
if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["JWT_AUTH_ENABLED"] = "false"
os.environ["AUTO_CREATE_SCHEMA"] = "true"
os.environ["LLM_API_KEY"] = ""
os.environ.pop("ALLOW_LLM_MOCK", None)

from app.config import get_settings
from app.db.models import AnalysisJob, LlmCallLog
from app.db.session import ensure_schema, get_session_factory, reset_engine_for_tests
from app.services.analysis.job import recover_stale_analysis_jobs
from app.services.llm.chat import LlmNotConfiguredError, call_json_llm
from app.utils.dt import utc_now


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    get_settings.cache_clear()
    reset_engine_for_tests(f"sqlite:///{TEST_DB.as_posix()}")
    ensure_schema()
    yield


def test_dev_allows_mock_and_logs():
    get_settings.cache_clear()
    os.environ["APP_ENV"] = "test"
    os.environ["LLM_API_KEY"] = ""
    os.environ.pop("ALLOW_LLM_MOCK", None)
    get_settings.cache_clear()
    assert get_settings().allow_llm_mock_effective is True
    result = call_json_llm("请输出 contract_type 与 potential_parties", feature="test_pre_analysis")
    assert result.get("contract_type")
    db = get_session_factory()()
    try:
        row = db.query(LlmCallLog).order_by(LlmCallLog.id.desc()).first()
        assert row is not None
        assert row.status == "mock"
        assert row.feature == "test_pre_analysis"
    finally:
        db.close()


def test_production_rejects_silent_mock(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.delenv("ALLOW_LLM_MOCK", raising=False)
    get_settings.cache_clear()
    assert get_settings().allow_llm_mock_effective is False
    with pytest.raises(LlmNotConfiguredError):
        call_json_llm("审查 dispute_points", feature="test_prod")
    get_settings.cache_clear()
    monkeypatch.setenv("APP_ENV", "test")


def test_recover_stale_running_jobs():
    job_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    db = get_session_factory()()
    try:
        db.add(
            AnalysisJob(
                job_id=job_id,
                contract_id=1,
                user_id=1,
                tenant_id="default",
                status="running",
                percent=40,
                attempts=1,
                locked_by="worker-old",
                locked_at=utc_now() - timedelta(hours=2),
                updated_at=utc_now() - timedelta(hours=2),
            )
        )
        db.commit()
    finally:
        db.close()

    os.environ["ANALYSIS_JOB_LOCK_TIMEOUT_SEC"] = "60"
    get_settings.cache_clear()
    stats = recover_stale_analysis_jobs()
    assert stats["recovered"] >= 1

    db = get_session_factory()()
    try:
        row = db.get(AnalysisJob, job_id)
        assert row is not None
        assert row.status == "failed"
        assert row.locked_by is None
        assert "重试" in (row.error_message or "")
    finally:
        db.close()
        os.environ.pop("ANALYSIS_JOB_LOCK_TIMEOUT_SEC", None)
        get_settings.cache_clear()
