from __future__ import annotations

import os
from pathlib import Path

from app import envfile


def write_env(tmp_path: Path, content: str) -> Path:
    path = tmp_path / ".env"
    path.write_text(content, encoding="utf-8")
    return path


def test_load_reads_pairs_and_skips_noise(tmp_path, monkeypatch):
    monkeypatch.delenv("PET_TEST_A", raising=False)
    monkeypatch.delenv("PET_TEST_B", raising=False)
    path = write_env(
        tmp_path,
        "# 注释\n\nPET_TEST_A=值A\n  PET_TEST_B = 'quoted value'  \n没有等号的行\n",
    )

    loaded = envfile.load(path)

    assert loaded == {"PET_TEST_A": "值A", "PET_TEST_B": "quoted value"}
    assert os.environ["PET_TEST_A"] == "值A"
    assert os.environ["PET_TEST_B"] == "quoted value"


def test_load_does_not_override_existing_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PET_TEST_A", "来自环境")
    path = write_env(tmp_path, "PET_TEST_A=来自文件\n")

    loaded = envfile.load(path)

    assert loaded == {}
    assert os.environ["PET_TEST_A"] == "来自环境"


def test_load_without_file_changes_nothing(tmp_path):
    assert envfile.load(tmp_path / "不存在.env") == {}


def test_load_empty_value_is_kept(tmp_path, monkeypatch):
    monkeypatch.delenv("PET_TEST_EMPTY", raising=False)
    path = write_env(tmp_path, "PET_TEST_EMPTY=\n")

    envfile.load(path)

    assert os.environ["PET_TEST_EMPTY"] == ""
