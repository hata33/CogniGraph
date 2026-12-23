"""LLM Gateway：统一入口，负责路由、降级、超时、用量统计与调用日志。

所有供应商都走 OpenAI 兼容的 /chat/completions，用 httpx 直接调用，
不引入 SDK，便于在面试中讲清楚每一层做了什么。
"""

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.llm.registry import Registry, RegistryError, get_registry
from app.llm.router import NoModelAvailable, plan
from app.models import LLMRequestLog

Message = dict[str, str]


class LLMError(RuntimeError):
    pass


@dataclass
class ChatResult:
    content: str
    model: str
    provider: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    attempts: list[dict[str, Any]] = field(default_factory=list)

    def json(self) -> Any:
        """模型被要求输出 JSON 时使用；容忍 ```json 围栏。"""
        text = self.content.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[1].rsplit("```", 1)[0]
        return json.loads(text)


class LLMGateway:
    def __init__(
        self,
        registry: Registry | None = None,
        client: httpx.Client | None = None,
    ):
        self.registry = registry or get_registry()
        self._client = client

    def _http(self) -> httpx.Client:
        # 共享连接池；超时按请求设置
        if self._client is None:
            self._client = httpx.Client()
        return self._client

    def available_models(self) -> list[dict[str, Any]]:
        return [
            {
                "name": m.name,
                "provider": m.provider,
                "tags": sorted(m.tags),
                "priority": m.priority,
                "available": m.available,
            }
            for m in sorted(self.registry.models.values(), key=lambda m: (m.priority, m.name))
        ]

    def route_preview(self, task: str, requested: str | None = None) -> list[str]:
        return [m.name for m in plan(self.registry, task, requested)]

    def chat(
        self,
        messages: list[Message],
        *,
        task: str = "chat",
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        json_mode: bool = False,
        db: Session | None = None,
    ) -> ChatResult:
        try:
            chain = plan(self.registry, task, model)
        except RegistryError:
            raise
        if not chain:
            raise NoModelAvailable("no model available: configure at least one API key")

        attempts: list[dict[str, Any]] = []
        started = time.perf_counter()
        last_error: str | None = None

        for spec in chain:
            t0 = time.perf_counter()
            try:
                content, usage = self._call(spec, messages, temperature, max_tokens, json_mode)
            except (httpx.HTTPError, LLMError) as e:
                last_error = str(e)
                attempts.append(
                    {
                        "model": spec.name,
                        "ok": False,
                        "ms": int((time.perf_counter() - t0) * 1000),
                        "error": last_error,
                    }
                )
                continue

            result = ChatResult(
                content=content,
                model=spec.name,
                provider=spec.provider,
                prompt_tokens=usage.get("prompt_tokens", 0),
                completion_tokens=usage.get("completion_tokens", 0),
                latency_ms=int((time.perf_counter() - started) * 1000),
                attempts=attempts,
            )
            self._log(db, task, model, spec.name, "success", result, attempts, None)
            return result

        latency = int((time.perf_counter() - started) * 1000)
        self._log(db, task, model, None, "failed", None, attempts, last_error, latency)
        raise LLMError(f"all models failed: {last_error}")

    def _call(self, spec, messages, temperature, max_tokens, json_mode):
        payload: dict[str, Any] = {
            "model": spec.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": min(max_tokens or spec.max_tokens, spec.max_tokens),
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        resp = self._http().post(
            f"{spec.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {os.environ[spec.api_key_env]}"},
            json=payload,
            timeout=spec.timeout_seconds,
        )
        if resp.status_code >= 400:
            raise LLMError(f"{spec.name} HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        try:
            content = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"{spec.name} malformed response: {str(data)[:300]}") from e
        return content, data.get("usage") or {}

    def _log(self, db, task, requested, served, status, result, attempts, error, latency=None):
        if db is None:
            return
        db.add(
            LLMRequestLog(
                task=task,
                requested_model=requested,
                served_model=served,
                status=status,
                prompt_tokens=result.prompt_tokens if result else 0,
                completion_tokens=result.completion_tokens if result else 0,
                latency_ms=result.latency_ms if result else (latency or 0),
                attempt_trace=json.dumps(attempts, ensure_ascii=False),
                error=error,
            )
        )
        db.commit()
