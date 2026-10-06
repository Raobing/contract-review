"""API 契约测试：分页与风控看板等前端可见字段。"""

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DB = Path(__file__).resolve().parent / "test_contract_api.db"
if TEST_DB.exists():
    TEST_DB.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["LLM_API_KEY"] = ""
os.environ["JWT_AUTH_ENABLED"] = "false"

from app.config import get_settings
from app.db.session import ensure_schema, get_session_factory, reset_engine_for_tests
from app.main import app
from app.db.models import ReviewTemplate, StandardClause, VectorDocument


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    get_settings.cache_clear()
    reset_engine_for_tests(f"sqlite:///{TEST_DB.as_posix()}")
    ensure_schema()
    db = get_session_factory()()
    try:
        if not db.get(VectorDocument, 1):
            db.add(
                VectorDocument(
                    tenant_id="default",
                    source_type="law",
                    source_id="law-1",
                    title="测试法条",
                    category="合同法",
                    content="甲方应支付货款",
                    law_status="现行",
                )
            )
        if not db.get(ReviewTemplate, "demo"):
            db.add(
                ReviewTemplate(
                    id="demo",
                    tenant_id="default",
                    name="演示模板",
                    contract_type_keywords="[]",
                    review_points="[]",
                    core_purposes="[]",
                    report_sections="[]",
                    prompt_rules="[]",
                    is_active=True,
                    is_system=False,
                )
            )
        from sqlalchemy import select, func

        n = db.execute(select(func.count()).select_from(StandardClause)).scalar_one()
        if n == 0:
            db.add(
                StandardClause(
                    tenant_id="default",
                    category="付款",
                    title="付款条款",
                    content="买方应在验收后30日内付款",
                    industry="通用",
                    is_public=True,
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


def test_knowledge_list_pagination(client):
    res = client.get("/api/knowledge/list", headers={"X-User-ID": "1"}, params={"page": 1, "pageSize": 8})
    assert res.status_code == 200
    data = res.json()
    assert "items" in data
    assert "total" in data
    assert data["page"] == 1
    assert data["pageSize"] == 8
    assert isinstance(data["total"], int)
    if data["items"]:
        item = data["items"][0]
        assert "title" in item
        assert "category" in item
        assert "law_status" in item


def test_templates_list_pagination(client):
    res = client.get("/api/templates", params={"page": 1, "page_size": 20})
    assert res.status_code == 200
    data = res.json()
    assert "items" in data
    assert "total" in data
    assert data["page"] == 1
    assert data["page_size"] == 20
    if data["items"]:
        assert "is_active" in data["items"][0]
        assert "report_sections" in data["items"][0]


def test_standards_clause_text(client):
    res = client.get("/api/standards", headers={"X-User-ID": "1"})
    assert res.status_code == 200
    data = res.json()
    assert "items" in data
    if data["items"]:
        assert "clause_text" in data["items"][0]
        assert "category" in data["items"][0]


def test_risk_dashboard_metrics(client):
    res = client.get("/api/risk-control/dashboard", headers={"X-User-ID": "1"})
    assert res.status_code == 200
    data = res.json()
    assert "metrics" in data
    for key in (
        "assessment_count",
        "avg_score",
        "open_risk_count",
        "overdue_obligation_count",
        "pending_exception_count",
        "blacklisted_counterparty_count",
        "active_rule_count",
    ):
        assert key in data["metrics"]
    assert "byLevel" in data
    assert "byConclusion" in data


def test_system_metrics_shape(client):
    res = client.get("/api/system/metrics")
    assert res.status_code == 200
    data = res.json()
    assert "timestamp" in data
    assert "runtime" in data
    assert "business" in data
    assert "jobs" in data


def test_error_format(client):
    res = client.get("/api/templates/not-exists-xxx/versions", headers={"X-User-ID": "1"})
    assert res.status_code == 404
    data = res.json()
    assert "error" in data
    assert "code" in data
    assert "requestId" in data
