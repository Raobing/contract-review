"""切块审查、混合检索融合、独立 worker 领取。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

TEST_DB = Path(__file__).resolve().parent / "test_review_pipeline.db"
if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["ANALYSIS_EXECUTOR"] = "worker"
os.environ["VECTOR_STORE"] = "local"
os.environ["LLM_API_KEY"] = ""
os.environ["JWT_AUTH_ENABLED"] = "false"
os.environ["AUTO_CREATE_SCHEMA"] = "true"

from app.config import get_settings
from app.db.models import Contract, User
from app.db.session import ensure_schema, get_session_factory, reset_engine_for_tests
from app.services.analysis.chunks import split_contract_chunks
from app.services.analysis.job import bind_analysis_request, create_analysis_job, structural_rule_check
from app.services.rag.knowledge import fuse_by_rrf
from app.workers.analysis_worker import claim_next_job


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    get_settings.cache_clear()
    reset_engine_for_tests(f"sqlite:///{TEST_DB.as_posix()}")
    ensure_schema()
    db = get_session_factory()()
    try:
        db.add(User(id=1, fingerprint_id="pipe-1", tenant_id="default", username="pipe", role="reviewer", status="active"))
        db.add(
            Contract(
                id=1,
                user_id=1,
                tenant_id="default",
                original_filename="long.docx",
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


def test_long_contract_chunks_keep_every_clause():
    body = "\n".join(f"第{i}条 甲方义务内容{i}。" + ("履行" * 400) for i in range(1, 9))
    chunks = split_contract_chunks(body, max_chars=1800)
    assert len(chunks) > 1
    covered = "\n".join(chunks)
    for i in range(1, 9):
        assert f"第{i}条" in covered
    assert all(len(chunk) <= 1800 for chunk in chunks)


def test_rrf_boosts_doc_found_by_both_channels():
    vector_hits = [
        {"content_hash": "a", "content": "向量甲", "retrieval": "vector", "score": 0.9},
        {"content_hash": "b", "content": "只在向量", "retrieval": "vector", "score": 0.8},
    ]
    keyword_hits = [
        {"content_hash": "a", "content": "向量甲", "retrieval": "keyword", "score": 0.4},
        {"content_hash": "c", "content": "只在关键词", "retrieval": "keyword", "score": 0.7},
    ]
    fused = fuse_by_rrf(vector_hits, keyword_hits)
    assert fused[0]["content_hash"] == "a"
    assert fused[0]["retrieval"] == "keyword+vector"
    assert fused[0]["rrf_score"] > fused[1]["rrf_score"]


def test_structural_rules_read_the_text():
    hits = structural_rule_check("甲方应在收到货物后支付货款。争议由签订地法院管辖。乙方承担违约责任。")
    titles = [item["title"] for item in hits]
    assert "缺少验收条款" in titles
    assert "缺少违约责任" not in titles
    assert "未约定争议解决方式" not in titles


def test_worker_claims_queued_job_once():
    db = get_session_factory()()
    try:
        job = create_analysis_job(db, 1, 1)
        bind_analysis_request(
            db,
            1,
            user_id=1,
            user_perspective="甲方",
            pre_analysis_data={"contract_type": "采购合同"},
        )
        first = claim_next_job(db, "worker-test")
        assert first is not None
        assert first["job_id"] == job["jobId"]
        assert "采购合同" in (first["request_json"] or "")
        second = claim_next_job(db, "worker-test-2")
        assert second is None
    finally:
        db.close()
