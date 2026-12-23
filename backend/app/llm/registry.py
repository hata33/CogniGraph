"""模型注册表：读取 config/models.yaml，并解析出哪些模型当前可用（密钥已配置）。"""

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from app.core.config import get_settings


class RegistryError(RuntimeError):
    pass


@dataclass(frozen=True)
class ModelSpec:
    name: str
    provider: str
    base_url: str
    api_key_env: str
    model: str
    tags: frozenset[str] = field(default_factory=frozenset)
    priority: int = 10
    max_tokens: int = 4096
    timeout_seconds: float = 60

    @property
    def available(self) -> bool:
        return bool(os.environ.get(self.api_key_env))


@dataclass(frozen=True)
class Registry:
    models: dict[str, ModelSpec]
    task_tags: dict[str, str]

    def get(self, name: str) -> ModelSpec:
        try:
            return self.models[name]
        except KeyError as e:
            raise RegistryError(f"unknown model: {name}") from e

    def tag_for(self, task: str) -> str:
        return self.task_tags.get(task, self.task_tags.get("chat", "chat"))


def load_registry(path: Path | None = None) -> Registry:
    path = path or get_settings().llm_models_path
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}

    models: dict[str, ModelSpec] = {}
    for item in raw.get("models", []):
        spec = ModelSpec(
            name=item["name"],
            provider=item["provider"],
            base_url=item["base_url"].rstrip("/"),
            api_key_env=item["api_key_env"],
            model=item.get("model", item["name"]),
            tags=frozenset(item.get("tags", [])),
            priority=int(item.get("priority", 10)),
            max_tokens=int(item.get("max_tokens", 4096)),
            timeout_seconds=float(item.get("timeout_seconds", raw.get("defaults", {}).get("timeout_seconds", 60))),
        )
        if spec.name in models:
            raise RegistryError(f"duplicate model name: {spec.name}")
        models[spec.name] = spec

    if not models:
        raise RegistryError("no models defined in models.yaml")
    return Registry(models=models, task_tags=dict(raw.get("tasks", {})))


@lru_cache
def get_registry() -> Registry:
    return load_registry()
