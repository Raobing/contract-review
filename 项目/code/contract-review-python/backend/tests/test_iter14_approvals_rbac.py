"""迭代 14：审批任务 assignee / 跨租户边界。"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DB = Path(__file__).resolve().parent / "test_iter14_approvals.db"
if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["JWT_AUTH_ENABLED"] = "false"
os.environ["AUTO_CREATE_SCHEMA"] = "true"
os.environ["VECTOR_STORE"] = "local"
os.environ["LLM_API_KEY"] = ""

from app.config import get_settings
from app.db.models import ApprovalInstance, ApprovalTask, Contract, User
from app.db.session import ensure_schema, get_session_factory, reset_engine_for_tests
from app.main import app
from app.services.rbac import ensure_default_role_permissions

SEED: dict[str, int] = {}


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    get_settings.cache_clear()
    reset_engine_for_tests(f"sqlite:///{TEST_DB.as_posix()}")
    ensure_schema()
    db = get_session_factory()()
    try:
        legal = User(
            fingerprint_id="iter14-legal",
            tenant_id="default",
            username="iter14-legal",
            role="legal_manager",
            status="active",
        )
        reviewer = User(
            fingerprint_id="iter14-reviewer",
            tenant_id="default",
            username="iter14-reviewer",
            role="reviewer",
            status="active",
        )
        peer = User(
            fingerprint_id="iter14-peer",
            tenant_id="default",
            username="iter14-peer",
            role="reviewer",
            status="active",
        )
        outsider = User(
            fingerprint_id="iter14-outsider",
            tenant_id="other",
            username="iter14-outsider",
            role="reviewer",
            status="active",
        )
        db.add_all([legal, reviewer, peer, outsider])
        db.flush()
        contract = Contract(
            user_id=reviewer.id,
            tenant_id="default",
            original_filename="c.txt",
            storage_path=str(Path(__file__).resolve()),
            document_key="iter14-doc",
            lifecycle_status="reviewed",
        )
        db.add(contract)
        db.flush()
        steps = [{"step_no": 1, "name": "法务", "assignee_type": "role", "assignee_value": "legal_manager"}]
        instance = ApprovalInstance(
            tenant_id="default",
            contract_id=contract.id,
            flow_name="test",
            status="running",
            current_step_no=1,
            steps_snapshot=json.dumps(steps),
            submitted_by=reviewer.id,
        )
        db.add(instance)
        db.flush()
        task = ApprovalTask(
            tenant_id="default",
            instance_id=instance.id,
            contract_id=contract.id,
            step_no=1,
            assignee_type="role",
            assignee_value="legal_manager",
            status="pending",
        )
        db.add(task)
        ensure_default_role_permissions(db, "default")
        ensure_default_role_permissions(db, "other")
        db.commit()
        db.refresh(task)
        db.refresh(legal)
        db.refresh(reviewer)
        db.refresh(outsider)
        db.refresh(peer)
        SEED.update(
            {
                "task_id": task.id,
                "instance_id": instance.id,
                "legal_id": legal.id,
                "reviewer_id": reviewer.id,
                "peer_id": peer.id,
                "outsider_id": outsider.id,
            }
        )
    finally:
        db.close()
    yield


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_non_assignee_cannot_decide(client):
    resp = client.post(
        f"/api/approvals/tasks/{SEED['task_id']}/decision",
        headers={"X-User-ID": str(SEED["reviewer_id"])},
        json={"decision": "approve"},
    )
    assert resp.status_code == 403


def test_cross_tenant_cannot_decide(client):
    resp = client.post(
        f"/api/approvals/tasks/{SEED['task_id']}/decision",
        headers={"X-User-ID": str(SEED["outsider_id"]), "X-Tenant-ID": "other"},
        json={"decision": "approve"},
    )
    assert resp.status_code == 404


def test_z_assignee_can_decide(client):
    resp = client.post(
        f"/api/approvals/tasks/{SEED['task_id']}/decision",
        headers={"X-User-ID": str(SEED["legal_id"])},
        json={"decision": "approve", "comment": "ok"},
    )
    assert resp.status_code == 200


def test_non_submitter_cannot_withdraw(client):
    resp = client.post(
        f"/api/approvals/instances/{SEED['instance_id']}/withdraw",
        headers={"X-User-ID": str(SEED["peer_id"])},
    )
    assert resp.status_code == 403


def test_list_tasks_hides_non_assignee_pending(client):
    # 新 pending 任务（legal 为 assignee）
    listed = client.get("/api/approvals/tasks", headers={"X-User-ID": str(SEED["reviewer_id"])})
    assert listed.status_code == 200
    ids = [i["id"] for i in listed.json().get("items") or []]
    assert SEED["task_id"] not in ids
