"""分析任务持久化相关单元测试。"""

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DB = Path(__file__).resolve().parent / "test_jobs.db"
if TEST_DB.exists():
    TEST_DB.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["LLM_API_KEY"] = ""
os.environ["JWT_AUTH_ENABLED"] = "false"
os.environ["APP_ENV"] = "test"

from app.config import get_settings
from app.db.models import Contract, User
from app.db.session import ensure_schema, get_session_factory, reset_engine_for_tests
from app.main import app
from app.services.analysis.job import create_analysis_job, get_active_job_row, load_job


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    get_settings.cache_clear()
    reset_engine_for_tests(f"sqlite:///{TEST_DB.as_posix()}")
    ensure_schema()
    db = get_session_factory()()
    try:
        if not db.get(User, 1):
            db.add(User(id=1, fingerprint_id="job-user-1", tenant_id="default", username="u1", role="reviewer", status="active"))
        if not db.get(Contract, 1):
            db.add(
                Contract(
                    id=1,
                    user_id=1,
                    tenant_id="default",
                    original_filename="t.docx",
                    storage_path="missing.docx",
                    lifecycle_status="draft",
                    approval_status="not_submitted",
                    risk_status="not_reviewed",
                )
            )
        db.commit()
    finally:
        db.close()
    yield


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_create_job_persists_and_blocks_duplicate():
    db = get_session_factory()()
    try:
        job = create_analysis_job(db, 1, 1)
        assert job["jobId"]
        assert get_active_job_row(db, 1) is not None
        loaded = load_job(db, 1)
        assert loaded["jobId"] == job["jobId"]
        with pytest.raises(ValueError):
            create_analysis_job(db, 1, 1)
    finally:
        db.close()


def test_analyze_status_reads_db(client):
    res = client.get("/api/contracts/analyze-status/1", headers={"X-User-ID": "1"})
    assert res.status_code == 200
    data = res.json()
    assert "status" in data
    assert "percent" in data
