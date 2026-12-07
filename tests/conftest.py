"""Shared fixtures. Every test runs against a temporary database and folders."""
from __future__ import annotations

import pytest

from trustchain.store import Store


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Keep tests away from the real data folders and from any .env settings."""
    monkeypatch.setattr("trustchain.trace.TRACES_DIR", tmp_path / "traces")
    monkeypatch.setattr("trustchain.trace.CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr("trustchain.extractor.CACHE_DIR", tmp_path / "cache")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("EXTRACTOR", raising=False)


@pytest.fixture
def store(tmp_path):
    db = Store(tmp_path / "test.db")
    yield db
    db.close()
