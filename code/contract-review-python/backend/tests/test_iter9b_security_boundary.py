"""安全边界：上传归属、文件签名、OnlyOffice URL 白名单、tenant 校验。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DB = Path(__file__).resolve().parent / "test_iter9b_sec.db"
if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["JWT_AUTH_ENABLED"] = "false"
os.environ["AUTO_CREATE_SCHEMA"] = "true"
os.environ["VECTOR_STORE"] = "local"
os.environ["LLM_API_KEY"] = ""
os.environ["JWT_SECRET"] = "test-secret-for-signing-documents-32chars"
os.environ["ONLYOFFICE_JWT_SECRET"] = "oo-test-secret"
os.environ["ONLYOFFICE_URL"] = "http://127.0.0.1:8088"
os.environ["APP_HOST"] = "http://127.0.0.1:3000"

from app.config import get_settings
from app.db.models import Contract, Counterparty, User
from app.db.session import ensure_schema, get_session_factory, reset_engine_for_tests
from app.main import app
from app.services.access import is_callback_url_allowed, sign_document_access, verify_document_access, verify_onlyoffice_token
from app.services.rbac import ensure_default_role_permissions

SEED = {"user1_id": 0, "other_cp_id": 0}


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    get_settings.cache_clear()
    reset_engine_for_tests(f"sqlite:///{TEST_DB.as_posix()}")
    ensure_schema()
    db = get_session_factory()()
    try:
        # ensure_schema 已 seed admin(id=1)，测试用户避开冲突
        u1 = User(fingerprint_id="sec-u1", tenant_id="default", username="sec-u1", role="reviewer", status="active")
        u2 = User(fingerprint_id="sec-u2", tenant_id="other", username="sec-u2", role="reviewer", status="active")
        db.add(u1)
        db.add(u2)
        db.flush()
        db.add(
            Contract(
                user_id=u1.id,
                tenant_id="default",
                original_filename="a.docx",
                storage_path=str(Path(__file__).resolve()),
                document_key="doc-key-1",
                content_type="application/octet-stream",
            )
        )
        db.add(
            Contract(
                user_id=u2.id,
                tenant_id="other",
                original_filename="b.docx",
                storage_path=str(Path(__file__).resolve()),
                document_key="doc-key-2",
                content_type="application/octet-stream",
            )
        )
        db.add(Counterparty(tenant_id="default", name="甲方", risk_level="unknown", blacklisted=False, status="active"))
        other_cp = Counterparty(tenant_id="other", name="乙方", risk_level="unknown", blacklisted=False, status="active")
        db.add(other_cp)
        ensure_default_role_permissions(db, "default")
        db.commit()
        db.refresh(u1)
        db.refresh(other_cp)
        SEED["user1_id"] = u1.id
        SEED["other_cp_id"] = other_cp.id
    finally:
        db.close()
    yield


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_upload_uses_principal_not_form_user(client, tmp_path):
    f = tmp_path / "t.txt"
    f.write_text("hello contract", encoding="utf-8")
    with f.open("rb") as fp:
        resp = client.post(
            "/api/contracts/upload",
            headers={"X-User-ID": str(SEED["user1_id"])},
            data={"userId": "999", "sensitivityLevel": "internal"},
            files={"file": ("t.txt", fp, "text/plain")},
        )
    assert resp.status_code == 403


def test_file_download_requires_auth_or_token(client):
    denied = client.get("/api/contracts/file/doc-key-1")
    assert denied.status_code in {401, 403}
    token = sign_document_access("doc-key-1", ttl_seconds=120)
    assert verify_document_access("doc-key-1", token)
    ok = client.get(f"/api/contracts/file/doc-key-1?token={token}")
    assert ok.status_code == 200


def test_file_download_owner_ok_other_forbidden(client):
    ok = client.get("/api/contracts/file/doc-key-1", headers={"X-User-ID": str(SEED["user1_id"])})
    assert ok.status_code == 200
    forbidden = client.get("/api/contracts/file/doc-key-2", headers={"X-User-ID": str(SEED["user1_id"])})
    assert forbidden.status_code in {403, 404}


def test_onlyoffice_callback_blocks_bad_url(client):
    resp = client.post(
        "/api/contracts/onlyoffice/callback",
        json={"status": 2, "key": "doc-key-1", "url": "http://evil.example.com/steal"},
    )
    assert resp.status_code == 200
    assert resp.json().get("error") == 1


def test_callback_url_allowlist():
    assert is_callback_url_allowed("http://127.0.0.1:8088/cache/files/x")
    assert not is_callback_url_allowed("http://evil.example.com/x")
    assert not is_callback_url_allowed("http://host.docker.internal/cache/x")
    assert not is_callback_url_allowed("http://127.0.0.1:9999/cache/x")


def test_tenant_patch_counterparty_blocked(client):
    resp = client.patch(
        f"/api/business/counterparties/{SEED['other_cp_id']}",
        headers={"X-User-ID": str(SEED["user1_id"])},
        json={"name": "hack"},
    )
    assert resp.status_code == 404


def test_storage_objects_requires_auth(client):
    denied = client.get("/api/system/storage/objects")
    assert denied.status_code == 401
    ok = client.get("/api/system/storage/objects", headers={"X-User-ID": str(SEED["user1_id"])})
    assert ok.status_code == 200
    items = ok.json().get("items") or []
    for item in items:
        assert "storage_path" not in item
        path_like = str(item.get("object_key") or "")
        assert ":\\" not in path_like and not path_like.startswith("/")


def test_onlyoffice_token_required_in_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    assert verify_onlyoffice_token(None, {}) is False
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()


def test_validate_production_secrets_flags_weak(monkeypatch):
    from app.services.access import validate_production_secrets

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET", "dev-local-secret")
    monkeypatch.setenv("ONLYOFFICE_JWT_SECRET", "onlyoffice")
    monkeypatch.setenv("CORS_ORIGINS", "*")
    get_settings.cache_clear()
    issues = validate_production_secrets()
    assert any("JWT_SECRET" in i for i in issues)
    assert any("ONLYOFFICE" in i for i in issues)
    assert any("CORS" in i for i in issues)
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()
