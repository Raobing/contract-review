"""迭代 13：登录验证码。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DB = Path(__file__).resolve().parent / "test_iter13_captcha.db"
if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["JWT_AUTH_ENABLED"] = "false"
os.environ["AUTO_CREATE_SCHEMA"] = "true"
# 仅在本模块 fixture 中开启，避免污染其它测试
os.environ["ALLOW_DEFAULT_ADMIN_PASSWORD"] = "true"
os.environ["VECTOR_STORE"] = "local"
os.environ["LLM_API_KEY"] = ""

from app.config import get_settings
from app.db.session import ensure_schema, reset_engine_for_tests
from app.main import app
from app.services.login_guard import _captcha_store


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    os.environ["LOGIN_CAPTCHA_ENABLED"] = "true"
    get_settings.cache_clear()
    reset_engine_for_tests(f"sqlite:///{TEST_DB.as_posix()}")
    ensure_schema()
    yield
    os.environ["LOGIN_CAPTCHA_ENABLED"] = "false"
    get_settings.cache_clear()


@pytest.fixture()
def client():
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c


def test_captcha_required_and_accepts_correct_answer(client):
    cap = client.get("/api/auth/captcha")
    assert cap.status_code == 200
    body = cap.json()
    assert body.get("enabled") is True
    cid = body["captchaId"]
    expected = _captcha_store[cid][0]

    denied = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
    assert denied.status_code == 400

    # 重新领取（上一题未消耗也行；这里再发一次确保）
    cap2 = client.get("/api/auth/captcha").json()
    cid2 = cap2["captchaId"]
    ans2 = _captcha_store[cid2][0]
    ok = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "admin123", "captchaId": cid2, "captchaAnswer": ans2},
    )
    assert ok.status_code == 200
    assert ok.json().get("token")
    assert expected is not None
