"""LLM Query Rewrite（Multi-Query）与 Reranker 适配器。

QueryRewriter：
- 有模型密钥：LLM 把一个查询改写为 3~5 个语义等价/互补的变体（同义改写、口径转换、拆解子问题），
  检索端 Multi-Query 已支持多路召回（retriever.query_rewriter 钩子）
- 无密钥：rewriter 为 None，检索退化为单查询——与"无模型也能跑"的平台约定一致

Reranker 适配器：
- APIReranker：调 OpenAI 兼容的 /rerank 接口（Qwen/DashScope、Cohere 风格），按相关性分数重排
- 无密钥 / 接口失败：退回 phrase_boost_reranker（V0.3 的确定性版）
- BGE cross-encoder 属本地模型部署，接口同 APIReranker（换 base_url 与 payload 适配即可）
"""

from __future__ import annotations

import os

from app.rag.fusion import Hit
from app.rag.retriever import phrase_boost_reranker

REWRITE_PROMPT = """你是检索查询改写器。把下面的查询改写为 {n} 个语义等价或互补的变体，用于多路召回：
- 同义改写（不同说法指同一事物）
- 口径转换（如"负债率" ↔ "资产负债率" ↔ "debt ratio"）
- 拆解子问题（复合问题拆成可独立检索的子问）

查询：{query}

只输出 JSON：{{"queries": ["变体1", "变体2", ...]}}"""


def make_query_rewriter(gateway, *, n: int = 4, model: str | None = None):
    """返回 retriever 兼容的 rewriter 函数；无模型时返回 None（单查询）。"""

    def rewrite(query: str) -> list[str]:
        result = gateway.chat(
            [{"role": "user", "content": REWRITE_PROMPT.format(n=n, query=query)}],
            task="rewrite",
            json_mode=True,
            temperature=0.2,
            max_tokens=500,
        )
        data = result.json()
        variants = [str(q).strip() for q in data.get("queries") or [] if str(q).strip()]
        return [query] + variants[:n]

    def safe_rewrite(query: str) -> list[str]:
        try:
            return rewrite(query)
        except Exception:  # noqa: BLE001 — 改写失败退回单查询
            return [query]

    safe_rewrite.uses_llm = True  # type: ignore[attr-defined]
    return safe_rewrite


def auto_query_rewriter():
    """有可用模型返回 LLM rewriter，无密钥返回 None（构建 Gateway 本身不抛错，要看注册表可用性）。"""
    try:
        from app.api.routes.llm import get_gateway
        from app.llm.registry import get_registry

        if not any(m.available for m in get_registry().models.values()):
            return None
        return make_query_rewriter(get_gateway())
    except Exception:  # noqa: BLE001
        return None


class APIReranker:
    """调 /rerank 风格接口重排。失败退回 phrase_boost。

    DashScope: POST {model, query, documents} → results[{index, relevance_score}]
    """

    def __init__(
        self,
        *,
        model: str = "gte-rerank",
        base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1",
        api_key_env: str = "DASHSCOPE_API_KEY",
        timeout: float = 10.0,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key_env = api_key_env
        self.timeout = timeout

    def __call__(self, query: str, hits: list[Hit]) -> list[Hit]:
        key = os.environ.get(self.api_key_env)
        if not key or not hits:
            return phrase_boost_reranker(query, hits)
        try:
            import httpx

            resp = httpx.post(
                f"{self.base_url}/rerank",
                headers={"Authorization": f"Bearer {key}"},
                json={"model": self.model, "query": query, "documents": [h.content for h in hits]},
                timeout=self.timeout,
            )
            if resp.status_code >= 400:
                return phrase_boost_reranker(query, hits)
            results = resp.json().get("results") or []
            order = sorted(results, key=lambda r: -r.get("relevance_score", 0.0))
            reranked = []
            for r in order:
                idx = r.get("index")
                if isinstance(idx, int) and 0 <= idx < len(hits):
                    h = hits[idx]
                    h.rank_scores["rerank"] = round(r.get("relevance_score", 0.0), 4)
                    reranked.append(h)
            seen: set[int] = set()
            unique = [h for h in reranked if not (h.chunk_id in seen or seen.add(h.chunk_id))]
            for h in hits:  # 兜底：接口漏掉的按原顺序补回
                if h.chunk_id not in seen:
                    unique.append(h)
                    seen.add(h.chunk_id)
            return unique
        except Exception:  # noqa: BLE001 — 网络/解析失败退回确定性重排
            return phrase_boost_reranker(query, hits)
