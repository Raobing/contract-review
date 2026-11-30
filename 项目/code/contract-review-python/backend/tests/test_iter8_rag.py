"""迭代 8：Milvus 检索、引用字段、rebuild 任务。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

TEST_DB = Path(__file__).resolve().parent / "test_iter8_rag.db"
if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["VECTOR_STORE"] = "local"
os.environ["JWT_AUTH_ENABLED"] = "false"
os.environ["AUTO_CREATE_SCHEMA"] = "true"
os.environ["LLM_API_KEY"] = ""

from app.config import get_settings
from app.db.session import ensure_schema, get_session_factory, reset_engine_for_tests
from app.main import app
from app.services.analysis.review_graph import _validate_citations_step
from app.services.rag.knowledge import get_relevant_knowledge, to_relevant_knowledge_item
from fastapi.testclient import TestClient


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    get_settings.cache_clear()
    reset_engine_for_tests(f"sqlite:///{TEST_DB.as_posix()}")
    ensure_schema()
    yield


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_citation_fields_present():
    item = to_relevant_knowledge_item(
        {
            "source_type": "law",
            "source_id": "civil-509",
            "chunk_id": "civil-509:0",
            "chunk_index": 0,
            "title": "民法典第五百零九条",
            "content": "全面履行义务",
            "score": 0.88,
            "law_status": "现行",
            "metadata": {"store": "local", "version": "现行"},
        }
    )
    assert item["source_id"] == "civil-509"
    assert item["chunk_id"] == "civil-509:0"
    assert item["hit_score"] == 0.88
    assert item["version"] == "现行"


def test_validate_citations_attach_source(client):
    db = get_session_factory()()
    try:
        evidence = get_relevant_knowledge(db, "付款 验收 违约责任", limit=4)
    finally:
        db.close()
    state = {
        "evidence": evidence,
        "analysis_result": {
            "dispute_points": [
                {"title": "付款不清", "legal_reference": "相关规定", "severity": "高"},
            ]
        },
    }
    out = _validate_citations_step(state)
    result = out["analysis_result"]
    assert "citations" in result
    point = result["dispute_points"][0]
    assert point.get("citation")
    assert point["citation"].get("unverified") is True
    assert point["citation"].get("source_id") is None

    if evidence:
        law = evidence[0].get("law") or evidence[0].get("title")
        matched_state = {
            "evidence": evidence,
            "analysis_result": {
                "dispute_points": [
                    {"title": "付款不清", "legal_reference": f"依据{law}", "severity": "高"},
                ]
            },
        }
        matched = _validate_citations_step(matched_state)["analysis_result"]["dispute_points"][0]["citation"]
        assert matched.get("source_id")
        assert matched.get("unverified") is False
        assert "hit_score" in matched


def test_rebuild_creates_system_job(client):
    resp = client.post("/api/knowledge/rebuild", headers={"X-User-ID": "1"})
    assert resp.status_code == 200
    body = resp.text
    assert "complete" in body or "sync_" in body
    assert "jobId" in body


def test_vector_status_local(client):
    resp = client.get("/api/knowledge/vector-status", headers={"X-User-ID": "1"})
    assert resp.status_code == 200
    data = resp.json()
    assert data.get("store") == "local"
    assert "documents" in data
