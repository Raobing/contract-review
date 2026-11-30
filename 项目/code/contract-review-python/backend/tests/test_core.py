import json
import os
from pathlib import Path

import pytest
from docx import Document
from fastapi.testclient import TestClient

# Isolate test DB before app import side effects
TEST_DB = Path(__file__).resolve().parent / "test_contract_review.db"
if TEST_DB.exists():
    TEST_DB.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["LLM_API_KEY"] = ""
os.environ["JWT_AUTH_ENABLED"] = "false"
os.environ["LOGIN_CAPTCHA_ENABLED"] = "false"

from app.config import get_settings
from app.db.session import ensure_schema, reset_engine_for_tests
from app.main import app
from app.services.contract_state_machine import validate_contract_action
from app.services.rag.knowledge import merge_channels_with_confidence


@pytest.fixture(scope="session", autouse=True)
def setup_db():
    get_settings.cache_clear()
    reset_engine_for_tests(f"sqlite:///{TEST_DB.as_posix()}")
    ensure_schema()
    yield


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_state_machine_blocks_open_risk_submit():
    result = validate_contract_action(
        {"lifecycle_status": "reviewed", "risk_status": "open", "approval_status": "not_submitted"},
        "submit_approval",
    )
    assert result["ok"] is False
    assert result["status"] == 409


def test_state_machine_requires_approved_before_sign():
    result = validate_contract_action(
        {"lifecycle_status": "approved", "risk_status": "cleared", "approval_status": "pending"},
        "mark_signed",
    )
    assert result["ok"] is False
    assert "审批通过" in result["error"]


def test_merge_channels_boosts_dual_hit():
    a = [{"content_hash": "x1", "title": "法条A", "score": 0.7, "rerank_score": 0.7}]
    b = [{"content_hash": "x1", "title": "法条A", "score": 0.6, "rerank_score": 0.6}]
    merged = merge_channels_with_confidence(a, b, limit=5)
    assert merged[0]["confidence_boost"] is True
    assert merged[0]["rerank_score"] == pytest.approx(0.75)


def _make_docx(path: Path) -> None:
    doc = Document()
    doc.add_heading("采购合同", level=1)
    doc.add_paragraph("甲方应在收到货物后支付货款。")
    doc.add_paragraph("乙方逾期交货的，按日承担违约金。")
    doc.add_paragraph("争议由合同签订地法院管辖。")
    doc.save(path)


def test_health(client):
    res = client.get("/api/system/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_identify_login_and_closed_loop(client, tmp_path):
    ident = client.post("/api/users/identify", json={"fingerprintId": "test-fp-1"})
    assert ident.status_code == 200
    user_id = ident.json()["userId"]

    login = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
    assert login.status_code == 200
    assert login.json()["token"]

    docx_path = tmp_path / "demo.docx"
    _make_docx(docx_path)
    with docx_path.open("rb") as f:
        upload = client.post(
            "/api/contracts/upload",
            headers={"X-User-ID": str(user_id)},
            files={"file": ("demo.docx", f, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            data={"userId": str(user_id)},
        )
    assert upload.status_code == 200
    contract_id = upload.json()["contractId"]

    pre = client.post(
        "/api/contracts/pre-analyze",
        headers={"X-User-ID": str(user_id)},
        json={"contractId": contract_id},
    )
    assert pre.status_code == 200
    pre_data = pre.json()
    assert pre_data.get("contract_type")

    analyze = client.post(
        "/api/contracts/analyze",
        headers={"X-User-ID": str(user_id)},
        json={"contractId": contract_id, "userPerspective": "甲方", "preAnalysisData": pre_data},
    )
    assert analyze.status_code == 202
    job_id = analyze.json()["jobId"]
    assert job_id

    # wait background analysis
    import time

    result = None
    for _ in range(40):
        status = client.get(f"/api/contracts/analyze-status/{contract_id}", headers={"X-User-ID": str(user_id)})
        assert status.status_code == 200
        body = status.json()
        if body.get("status") == "completed" and body.get("percent", 0) >= 100:
            result = body.get("result")
            break
        time.sleep(0.25)
    assert result is not None
    assert "dispute_points" in result

    sync = client.post(
        f"/api/risks/contracts/{contract_id}/sync-from-analysis",
        headers={"X-User-ID": str(user_id)},
    )
    assert sync.status_code == 200
    assert sync.json()["synced"] > 0

    # open risk should block approval
    blocked = client.post(
        f"/api/approvals/contracts/{contract_id}/submit",
        headers={"X-User-ID": str(user_id)},
    )
    assert blocked.status_code == 409

    risks = client.get(f"/api/risks/contracts/{contract_id}", headers={"X-User-ID": str(user_id)})
    assert risks.status_code == 200
    items = risks.json()["items"]
    assert items
    for item in items:
        patched = client.patch(
            f"/api/risks/{item['id']}",
            headers={"X-User-ID": str(user_id)},
            json={"status": "resolved", "comment": "已整改"},
        )
        assert patched.status_code == 200

    submitted = client.post(
        f"/api/approvals/contracts/{contract_id}/submit",
        headers={"X-User-ID": str(user_id)},
    )
    assert submitted.status_code == 202
    assert submitted.json()["instanceId"]
