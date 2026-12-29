import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

LLM_ENV = ("PET_LLM_BASE_URL", "PET_LLM_API_KEY", "PET_LLM_MODEL")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PET_DB_PATH", str(tmp_path / "test.db"))
    for name in LLM_ENV:
        monkeypatch.delenv(name, raising=False)

    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def llm_broken(monkeypatch):
    """配上 LLM 但地址是死的，用来验证回退到规则引擎。"""
    for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PET_LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("PET_LLM_API_KEY", "test-only-not-a-real-key")
    monkeypatch.setenv("PET_LLM_MODEL", "test-model")
