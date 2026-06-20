"""Application settings loaded from YAML + environment.

Precedence (highest first): constructor args > NOOD_* env vars > .env file > config.yaml.
Point at an alternate YAML file with the ``NOOD_CONFIG_FILE`` environment variable.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

CONFIG_FILE_ENV = "NOOD_CONFIG_FILE"
DEFAULT_CONFIG_FILE = "config.yaml"

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class YamlConfigSettingsSource(PydanticBaseSettingsSource):
    """Pydantic settings source that reads values from a YAML file.

    The file path comes from ``NOOD_CONFIG_FILE`` (default: ``config.yaml`` in the
    current working directory). A missing file yields no values rather than an error.
    """

    def __init__(self, settings_cls: type[BaseSettings]) -> None:
        super().__init__(settings_cls)
        path = Path(os.environ.get(CONFIG_FILE_ENV, DEFAULT_CONFIG_FILE))
        data: dict[str, Any] = {}
        if path.is_file():
            with path.open("r", encoding="utf-8") as handle:
                loaded = yaml.safe_load(handle)
            if isinstance(loaded, dict):
                data = loaded
        self._data = data

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return self._data.get(field_name), field_name, False

    def __call__(self) -> dict[str, Any]:
        values: dict[str, Any] = {}
        for field_name, field in self.settings_cls.model_fields.items():
            value, key, _ = self.get_field_value(field, field_name)
            if value is not None:
                values[key] = value
        return values


class Settings(BaseSettings):
    """Resolved configuration for nood-code-agent."""

    model_config = SettingsConfigDict(
        env_prefix="NOOD_",
        env_file=".env",
        extra="ignore",
    )

    ollama_host: str = "http://localhost:11434"
    router_model: str = "qwen3:1.7b"
    coder_model: str = "qwen2.5-coder:7b"
    embed_model: str = "nomic-embed-text"
    keep_alive: str = "5m"
    context_limit: int = Field(default=8192, gt=0)
    request_timeout: float = Field(default=60.0, gt=0)
    workspace_path: Path = Field(default_factory=Path.cwd)
    log_level: LogLevel = "INFO"

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            YamlConfigSettingsSource(settings_cls),
            file_secret_settings,
        )


def get_settings() -> Settings:
    """Build a fresh :class:`Settings` from the current environment and config file."""
    return Settings()
