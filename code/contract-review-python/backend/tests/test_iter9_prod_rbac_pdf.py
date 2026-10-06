"""迭代 9：生产鉴权、RBAC、PDF、真实指标。"""

from __future__ import annotations

import os
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

TEST_DB = Path(__file__).resolve().parent / "test_iter9.db"
if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["JWT_AUTH_ENABLED"] = "false"
os.environ["AUTO_CREATE_SCHEMA"] = "true"
os.environ["LLM_API_KEY"] = ""
os.environ["VECTOR_STORE"] = "local"
os.environ["JWT_SECRET"] = "test-secret"

from app.config import get_settings
from app.db.models import Contract
from app.db.session import ensure_schema, get_session_factory, reset_engine_for_tests
from app.main import app
from app.services.document.pdf_report import build_annotation_pdf, build_review_report_pdf
from app.services.rbac import has_permission, list_role_permissions, set_role_permissions


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    get_settings.cache_clear()
    reset_engine_for_tests(f"sqlite:///{TEST_DB.as_posix()}")
    ensure_schema()
    db = get_session_factory()()
    try:
        db.add(
            Contract(
                tenant_id="default",
                user_id=1,
                original_filename="demo.docx",
                content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                storage_path="",
                analysis_result='{"overall_risk_level":"中","summary":"演示","dispute_points":[{"title":"付款不清","severity":"高","original_clause":"付款","suggested_revision":"明确付款日","citation":{"source_id":"civil-509","chunk_id":"civil-509:0","hit_score":0.9,"version":"现行"}}],"citations":[{"source_id":"civil-509","chunk_id":"civil-509:0","hit_score":0.9}]}',
                analysis_status="completed",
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


def test_pdf_report_is_real_pdf():
    pdf = build_review_report_pdf(
        contract_name="demo.docx",
        analysis={"overall_risk_level": "中", "summary": "ok", "dispute_points": [{"title": "t", "severity": "高"}]},
        contract_id=1,
    )
    assert pdf.startswith(b"%PDF")
    assert b"placeholder" not in pdf


def test_annotation_pdf_is_real_pdf():
    pdf = build_annotation_pdf(
        contract_name="demo.docx",
        analysis={"dispute_points": [{"title": "风险A", "severity": "中", "original_clause": "条款"}]},
        contract_id=1,
    )
    assert pdf.startswith(b"%PDF")


def test_export_report_endpoint(client):
    resp = client.get("/api/contracts/1/export-report", headers={"X-User-ID": "1"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/pdf")
    assert resp.content.startswith(b"%PDF")


def test_pdf_annotations_endpoint(client):
    resp = client.get("/api/contracts/1/pdf-annotations", headers={"X-User-ID": "1"})
    assert resp.status_code == 200
    assert resp.content.startswith(b"%PDF")


def test_rbac_persist_and_check():
    db = get_session_factory()()
    try:
        items = list_role_permissions(db, tenant_id="default")
        assert any(i["role"] == "admin" for i in items)
        assert has_permission(db, tenant_id="default", role="reviewer", permission="contract:read")
        assert not has_permission(db, tenant_id="default", role="reviewer", permission="organization:write")
        set_role_permissions(db, tenant_id="default", role="reviewer", permissions=["contract:read"], updated_by=1)
        assert not has_permission(db, tenant_id="default", role="reviewer", permission="contract:write")
        # 恢复
        set_role_permissions(
            db,
            tenant_id="default",
            role="reviewer",
            permissions=["contract:read", "contract:write", "approval:read", "risk:read", "knowledge:read", "organization:read", "system:read"],
            updated_by=1,
        )
    finally:
        db.close()


def test_metrics_has_cpu_and_rss(client):
    resp = client.get("/api/system/metrics")
    assert resp.status_code == 200
    runtime = resp.json()["runtime"]
    assert "cpu_percent" in runtime
    assert runtime["memory_mb"]["rss"] > 0


def test_health_vector_store_unified(client):
    resp = client.get("/api/system/health")
    assert resp.status_code == 200
    checks = resp.json()["checks"]
    assert checks.get("vector_store") in {"local", "milvus"}


def test_production_rejects_x_user_id_only(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_AUTH_ENABLED", "true")
    monkeypatch.setenv("ALLOW_LLM_MOCK", "false")
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.effective_jwt_auth_enabled is True
    assert settings.allow_llm_mock_effective is False
    assert settings.allow_x_user_id_auth is False

    from app.api.deps import get_principal
    from app.db.session import get_session_factory
    from fastapi import HTTPException
    from starlette.requests import Request

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/organization/roles",
        "headers": [(b"x-user-id", b"1")],
        "query_string": b"",
        "client": ("127.0.0.1", 1),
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
        monkeypatch.delenv("ALLOW_LLM_MOCK", raising=False)
        get_settings.cache_clear()


def test_jwt_allows_organization_roles(client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    settings = get_settings()
    token = jwt.encode(
        {"sub": "1", "userId": 1, "tenantId": "default", "role": "admin"},
        settings.jwt_secret,
        algorithm="HS256",
    )
    # 注意：create_app 已缓存 settings；此处验证 deps 层 JWT 可用
    from app.api.deps import get_principal
    from app.db.session import get_session_factory
    from starlette.requests import Request

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/organization/roles",
        "headers": [(b"authorization", f"Bearer {token}".encode())],
        "query_string": b"",
        "client": ("127.0.0.1", 1),
        "server": ("test", 80),
        "scheme": "http",
    }
    request = Request(scope)
    db = get_session_factory()()
    try:
        principal = get_principal(request=request, db=db, x_user_id=None, x_tenant_id=None, authorization=f"Bearer {token}")
        assert principal.user_id == 1
        assert has_permission(db, tenant_id="default", role="admin", permission="organization:write")
    finally:
        db.close()
        monkeypatch.setenv("APP_ENV", "test")
        get_settings.cache_clear()
