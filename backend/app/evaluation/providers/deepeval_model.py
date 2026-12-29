"""DeepEval 自定义 Judge Model：评估模型复用 CogniGraph LLM Gateway。

本模块与 deepeval_adapter 一样只在 deepeval 可安装时被导入（registry 守门），
因此直接继承 DeepEvalBaseLLM——native/base/registry 不 import 本模块即保持零依赖。

DeepEvalBaseLLM 4.3.7 契约：load_model / get_model_name / generate / a_generate。
- generate(prompt, schema=None)：同步 httpx 调 Gateway（task 可配，默认 reasoning，
  支持单独配置 Judge Model 与路由任务）；
- schema 非 None（官方指标的结构化输出）：json_mode=True，模型输出 JSON 文本，
  解析与校验是 DeepEval 自己的重试语义，不在这里吞；
- a_generate：asyncio.to_thread（Gateway 是同步客户端，不能阻塞事件循环）；
- 温度固定 0.0：评估必须可复现；
- 模型调用失败（NoModelAvailable / LLMError）原样上抛——由 adapter 决定
  skipped 还是 error，不隐藏失败也不填假值。
"""

from __future__ import annotations

import asyncio
from typing import Any

from deepeval.models import DeepEvalBaseLLM

from app.llm.gateway import LLMGateway


class GatewayJudgeModel(DeepEvalBaseLLM):
    """LLM Gateway → DeepEval 模型适配器。

    用法：FaithfulnessMetric(threshold=0.7, model=GatewayJudgeModel(task="evaluation"))
    """

    def __init__(
        self,
        gateway: LLMGateway | None = None,
        *,
        task: str = "reasoning",
        model: str | None = None,
    ) -> None:
        self._gateway = gateway
        self.task = task
        self.model = model
        self.calls: list[dict[str, Any]] = []  # 观测：prompt 摘要 + 用量（测试与审计）

    # ---- DeepEvalBaseLLM 契约 ----

    def load_model(self) -> LLMGateway:
        if self._gateway is None:
            from app.api.routes.llm import get_gateway

            self._gateway = get_gateway()
        return self._gateway

    def get_model_name(self) -> str:
        # 真实模型名在 Gateway 路由后才有；给可读稳定标识（评估记录用它区分 judge）
        return self.model or f"cognigraph-gateway:{self.task}"

    def generate(self, prompt: str, schema: Any = None, **kwargs: Any) -> str:
        gw = self.load_model()
        result = gw.chat(
            [{"role": "user", "content": prompt}],
            task=self.task,
            model=self.model,
            temperature=0.0,
            json_mode=schema is not None,
        )
        content = getattr(result, "content", None) or ""
        self.calls.append(
            {
                "prompt_head": prompt[:120],
                "prompt_tokens": getattr(result, "prompt_tokens", None),
                "completion_tokens": getattr(result, "completion_tokens", None),
                "json_mode": schema is not None,
            }
        )
        return content

    async def a_generate(self, prompt: str, schema: Any = None, **kwargs: Any) -> str:
        return await asyncio.to_thread(self.generate, prompt, schema, **kwargs)

    def supports_json_mode(self) -> bool:  # pragma: no cover - DeepEval 能力探测
        return True
