"""迭代 6：生产鉴权收紧与审计中间件。"""

from __future__ import annotations

import os
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

TEST_DB = Path(__file__).resolve().parent / "test_iter6_security.db"
if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["JWT_AUTH_ENABLED"] = "false"
os.environ["AUTO_CREATE_SCHEMA"] = "true"
os.environ["JWT_SECRET"] = "test-secret"

from app.config import get_settings
from app.db.models import AuditLog
from app.db.session import ensure_schema, get_session_factory, reset_engine_for_tests
from app.main import app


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


def test_cors_and_jwt_settings_production_defaults():
    get_settings.cache_clear()
    os.environ["APP_ENV"] = "production"
    os.environ["JWT_AUTH_ENABLED"] = "false"
    os.environ["CORS_ORIGINS"] = "*"
    s = get_settings()
    assert s.effective_jwt_auth_enabled is True
    assert s.allow_x_user_id_auth is False
    assert "*" not in s.cors_origin_list
    get_settings.cache_clear()
    os.environ["APP_ENV"] = "test"
    os.environ["JWT_AUTH_ENABLED"] = "false"


def test_prod_rejects_x_user_id_only(client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_AUTH_ENABLED", "true")
    get_settings.cache_clear()
    # 重建 app 内 settings 缓存后，依赖 get_settings() 每次读取；此处直接测 deps 逻辑
    from app.api.deps import get_principal
    from app.db.session import get_session_factory
    from starlette.requests import Request
    from fastapi import HTTPException

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/audit/logs",
        "headers": [(b"x-user-id", b"1")],
        "query_string": b"",
        "client": ("127.0.0.1", 123),
        "server": ("test", 80),
        "scheme": "http",
    }
    request = Request(scope)
    db = get_session_factory()()
    try:
        with pytest.raises(HTTPException) as ei:
            get_principal(request=request, db=db, x_user_id="1", x_tenant_id=None, authorization=None)
        assert ei.value.status_code == 401
    finally:
        db.close()
        monkeypatch.setenv("APP_ENV", "test")
        monkeypatch.setenv("JWT_AUTH_ENABLED", "false")
        get_settings.cache_clear()


def test_audit_middleware_writes_on_post(client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("JWT_AUTH_ENABLED", "false")
    get_settings.cache_clear()
    # 开发模式可用 X-User-ID
    before = get_session_factory()()
    try:
        n0 = before.query(AuditLog).count()
    finally:
        before.close()

    resp = client.post("/api/system/jobs", headers={"X-User-ID": "1"}, json={"type": "audit-test"})
    assert resp.status_code in (200, 201), resp.text
    assert resp.headers.get("X-Request-ID")

    db = get_session_factory()()
    try:
        rows = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(5).all()
        assert any("POST /api/system/jobs" in (r.action or "") for r in rows)
        assert db.query(AuditLog).count() >= n0 + 1
    finally:
        db.close()


def test_jwt_token_works_when_enabled(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    settings = get_settings()
    token = jwt.encode(
        {"sub": "1", "userId": 1, "tenantId": "default", "role": "admin"},
        settings.jwt_secret,
        algorithm="HS256",
    )
    from app.api.deps import get_principal
    from app.db.session import get_session_factory
    from starlette.requests import Request

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/audit/logs",
        "headers": [(b"authorization", f"Bearer {token}".encode())],
        "query_string": b"",
        "client": ("127.0.0.1", 123),
        "server": ("test", 80),
        "scheme": "http",
    }
    request = Request(scope)
    db = get_session_factory()()
    try:
        principal = get_principal(
            request=request,
            db=db,
            x_user_id=None,
            x_tenant_id=None,
            authorization=f"Bearer {token}",
        )
        assert principal.user_id == 1
    finally:
        db.close()
        monkeypatch.setenv("APP_ENV", "test")
        get_settings.cache_clear()
