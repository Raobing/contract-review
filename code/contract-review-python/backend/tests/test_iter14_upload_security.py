"""迭代 14：上传大小 / 魔数 / 空文件。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TEST_DB = Path(__file__).resolve().parent / "test_iter14_upload.db"
if TEST_DB.exists():
    TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["JWT_AUTH_ENABLED"] = "false"
os.environ["AUTO_CREATE_SCHEMA"] = "true"
os.environ["MAX_UPLOAD_MB"] = "1"
os.environ["VECTOR_STORE"] = "local"
os.environ["LLM_API_KEY"] = ""

from app.config import get_settings
from app.db.session import ensure_schema, reset_engine_for_tests
from app.main import app


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    get_settings.cache_clear()
    reset_engine_for_tests(f"sqlite:///{TEST_DB.as_posix()}")
    ensure_schema()
    yield


@pytest.fixture()
def client():
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c


def test_empty_file_rejected(client):
    resp = client.post(
        "/api/contracts/upload",
        headers={"X-User-ID": "1"},
        data={"sensitivityLevel": "internal"},
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    assert resp.status_code == 400


def test_fake_pdf_extension_rejected(client, tmp_path):
    fake = tmp_path / "fake.pdf"
    fake.write_text("not a pdf", encoding="utf-8")
    with fake.open("rb") as fp:
        resp = client.post(
            "/api/contracts/upload",
            headers={"X-User-ID": "1"},
            data={"sensitivityLevel": "internal"},
            files={"file": ("fake.pdf", fp, "application/pdf")},
        )
    assert resp.status_code == 400


def test_oversized_file_rejected(client, tmp_path):
    big = tmp_path / "big.txt"
    big.write_bytes(b"x" * (1024 * 1024 + 10))
    with big.open("rb") as fp:
        resp = client.post(
            "/api/contracts/upload",
            headers={"X-User-ID": "1"},
            data={"sensitivityLevel": "internal"},
            files={"file": ("big.txt", fp, "text/plain")},
        )
    assert resp.status_code == 413
