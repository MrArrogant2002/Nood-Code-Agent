"""Tests for configuration loading and precedence."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from nood.config.settings import CONFIG_FILE_ENV, Settings


def test_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CONFIG_FILE_ENV, str(tmp_path / "absent.yaml"))
    monkeypatch.delenv("NOOD_ROUTER_MODEL", raising=False)
    settings = Settings(_env_file=None)
    assert settings.router_model == "qwen3:1.7b"
    assert settings.coder_model == "qwen2.5-coder:7b"


def test_yaml_is_loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "config.yaml"
    config.write_text("router_model: from_yaml\n", encoding="utf-8")
    monkeypatch.setenv(CONFIG_FILE_ENV, str(config))
    monkeypatch.delenv("NOOD_ROUTER_MODEL", raising=False)
    settings = Settings(_env_file=None)
    assert settings.router_model == "from_yaml"


def test_env_overrides_yaml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "config.yaml"
    config.write_text("router_model: from_yaml\n", encoding="utf-8")
    monkeypatch.setenv(CONFIG_FILE_ENV, str(config))
    monkeypatch.setenv("NOOD_ROUTER_MODEL", "from_env")
    settings = Settings(_env_file=None)
    assert settings.router_model == "from_env"


def test_missing_yaml_file_is_not_fatal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CONFIG_FILE_ENV, str(tmp_path / "does-not-exist.yaml"))
    settings = Settings(_env_file=None)
    assert settings.ollama_host == "http://localhost:11434"


def test_invalid_value_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CONFIG_FILE_ENV, raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, context_limit=-1)


def test_invalid_log_level_raises() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, log_level="VERBOSE")  # type: ignore[arg-type]
