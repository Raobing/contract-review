"""迭代 10：登录锁定 / 弱口令策略 / 分组与增量审查。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DB = Path(__file__).resolve().parent / "test_iter10.db"
if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["JWT_AUTH_ENABLED"] = "false"
os.environ["AUTO_CREATE_SCHEMA"] = "true"
os.environ["VECTOR_STORE"] = "local"
os.environ["LLM_API_KEY"] = ""
os.environ["LOGIN_MAX_FAILURES"] = "3"
os.environ["LOGIN_LOCK_MINUTES"] = "30"
os.environ["LOGIN_RATE_LIMIT_PER_MINUTE"] = "100"
os.environ["ALLOW_DEFAULT_ADMIN_PASSWORD"] = "true"
os.environ["LOGIN_CAPTCHA_ENABLED"] = "false"

from app.api.routes.auth import hash_password
from app.config import get_settings
from app.db.models import Contract, ContractVersion, User
from app.db.session import ensure_schema, get_session_factory, reset_engine_for_tests
from app.main import app
from app.utils.dt import utc_now


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    get_settings.cache_clear()
    reset_engine_for_tests(f"sqlite:///{TEST_DB.as_posix()}")
    ensure_schema()
    db = get_session_factory()()
    try:
        u = User(
            fingerprint_id="i10-u1",
            tenant_id="default",
            username="lockme",
            password_hash=hash_password("GoodPass1"),
            role="reviewer",
            status="active",
        )
        db.add(u)
        db.flush()
        c1 = Contract(
            user_id=u.id,
            tenant_id="default",
            original_filename="a.txt",
            storage_path=str(Path(__file__).resolve()),
            document_key="g-a",
            content_type="text/plain",
            status="Uploaded",
        )
        c2 = Contract(
            user_id=u.id,
            tenant_id="default",
            original_filename="b.txt",
            storage_path=str(Path(__file__).resolve()),
            document_key="g-b",
            content_type="text/plain",
            status="Uploaded",
        )
        db.add(c1)
        db.add(c2)
        db.flush()
        db.add(
            ContractVersion(
                contract_id=c1.id,
                version_no=1,
                source_action="seed",
                content_text="甲方应在30日内付款。",
                created_by=u.id,
            )
        )
        db.commit()
        global USER_ID, C1, C2
        USER_ID, C1, C2 = u.id, c1.id, c2.id
    finally:
        db.close()
    yield


USER_ID = 0
C1 = 0
C2 = 0


@pytest.fixture()
def client():
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()


def test_login_lockout_after_failures(client):
    for _ in range(3):
        bad = client.post("/api/auth/login", json={"username": "lockme", "password": "wrong"})
        assert bad.status_code == 401
    locked = client.post("/api/auth/login", json={"username": "lockme", "password": "wrong"})
    assert locked.status_code == 423
    # 正确密码在锁定期仍拒绝
    still = client.post("/api/auth/login", json={"username": "lockme", "password": "GoodPass1"})
    assert still.status_code == 423


def test_default_password_forbidden_in_production(monkeypatch, client):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ALLOW_DEFAULT_ADMIN_PASSWORD", "false")
    monkeypatch.setenv("JWT_AUTH_ENABLED", "true")
    monkeypatch.setenv("LOGIN_CAPTCHA_ENABLED", "false")
    get_settings.cache_clear()
    try:
        resp = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        assert resp.status_code == 403
        detail = resp.json().get("detail")
        code = detail.get("code") if isinstance(detail, dict) else None
        # 兼容异常处理器把 detail 展平为字符串的情况
        assert code == "DEFAULT_PASSWORD_FORBIDDEN" or "默认" in str(detail) or "DEFAULT_PASSWORD" in str(detail)
    finally:
        monkeypatch.setenv("APP_ENV", "test")
        monkeypatch.setenv("ALLOW_DEFAULT_ADMIN_PASSWORD", "true")
        monkeypatch.setenv("JWT_AUTH_ENABLED", "false")
        get_settings.cache_clear()


def test_group_create_list_delete(client):
    # 解锁 lockme 以便后续需要时可用；本用例用 X-User-ID
    db = get_session_factory()()
    try:
        u = db.get(User, USER_ID)
        u.failed_login_count = 0
        u.locked_until = None
        db.commit()
    finally:
        db.close()

    headers = {"X-User-ID": str(USER_ID)}
    created = client.post("/api/contracts/groups", headers=headers, json={"contractIds": [C1, C2], "name": "组A"})
    assert created.status_code == 200
    gid = created.json()["groupId"]
    assert gid >= 1
    detail = client.get(f"/api/contracts/groups/{gid}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["count"] == 2
    exported = client.get(f"/api/contracts/groups/{gid}/export", headers=headers)
    assert exported.status_code == 200
    assert len(exported.json()["items"]) == 2
    deleted = client.delete(f"/api/contracts/groups/{gid}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["ungrouped"] == 2


def test_incremental_review_detects_changes(client, tmp_path):
    # 写入与 baseline 不同的当前文件
    f = tmp_path / "cur.txt"
    f.write_text("甲方应在15日内付款，并承担违约金。", encoding="utf-8")
    db = get_session_factory()()
    try:
        c = db.get(Contract, C1)
        c.storage_path = str(f)
        db.commit()
    finally:
        db.close()
    resp = client.post(f"/api/contracts/{C1}/review-incremental", headers={"X-User-ID": str(USER_ID)}, json={})
    assert resp.status_code == 200
    body = resp.json()
    assert body["changeCount"] > 0
    assert body["highlights"]
    assert utc_now()  # smoke import


def test_utc_now_is_naive():
    n = utc_now()
    assert n.tzinfo is None
