"""迭代 11：风控规则引擎。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DB = Path(__file__).resolve().parent / "test_iter11_risk.db"
if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["JWT_AUTH_ENABLED"] = "false"
os.environ["AUTO_CREATE_SCHEMA"] = "true"
os.environ["VECTOR_STORE"] = "local"
os.environ["LLM_API_KEY"] = ""

from app.api.deps import dumps_json
from app.config import get_settings
from app.db.models import Contract, ContractRiskItem, RiskRule, User
from app.db.session import ensure_schema, get_session_factory, reset_engine_for_tests
from app.main import app
from app.services.risk_engine import evaluate_contract_risks


@pytest.fixture(scope="module", autouse=True)
def setup_db(tmp_path_factory):
    get_settings.cache_clear()
    reset_engine_for_tests(f"sqlite:///{TEST_DB.as_posix()}")
    ensure_schema()
    tmp = tmp_path_factory.mktemp("risk")
    f = tmp / "c.txt"
    f.write_text("本合同约定无限责任，未约定争议解决方式。", encoding="utf-8")
    db = get_session_factory()()
    try:
        u = User(fingerprint_id="r11", tenant_id="default", username="r11", role="reviewer", status="active")
        db.add(u)
        db.flush()
        c = Contract(
            user_id=u.id,
            tenant_id="default",
            original_filename="c.txt",
            storage_path=str(f),
            document_key="risk-c1",
            content_type="text/plain",
            risk_status="open",
            status="Uploaded",
        )
        db.add(c)
        db.flush()
        db.add(
            ContractRiskItem(
                tenant_id="default",
                contract_id=c.id,
                severity="高",
                title="付款周期不合理",
                status="open",
            )
        )
        db.add(
            RiskRule(
                tenant_id="default",
                name="测-无限责任",
                score=30,
                is_active=True,
                condition_json=dumps_json({"type": "keyword", "keywords": ["无限责任"]}),
            )
        )
        db.commit()
        global USER_ID, CONTRACT_ID
        USER_ID, CONTRACT_ID = u.id, c.id
    finally:
        db.close()
    yield


USER_ID = 0
CONTRACT_ID = 0


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_engine_hits_keyword_and_open_risk():
    db = get_session_factory()()
    try:
        c = db.get(Contract, CONTRACT_ID)
        result = evaluate_contract_risks(db, tenant_id="default", contract=c)
    finally:
        db.close()
    assert result["score"] >= 30
    assert result["conclusion"] in {"review", "reject"}
    assert any("无限责任" in (i.get("name") or "") or "无限责任" in str(i.get("note")) for i in result["items"])
    assert any(i.get("riskItemId") for i in result["items"])


def test_assess_api_persists_detail(client):
    resp = client.post(f"/api/risk-control/contracts/{CONTRACT_ID}/assess", headers={"X-User-ID": str(USER_ID)})
    assert resp.status_code == 200
    body = resp.json()
    assert body["score"] >= 30
    assert body["item"]["items"]
    got = client.get(f"/api/risk-control/contracts/{CONTRACT_ID}/assessment", headers={"X-User-ID": str(USER_ID)})
    assert got.status_code == 200
    assert got.json()["item"]["items"]
