"""AnythingLLM 集成层：开源知识库引擎作为第三检索 Provider。

集成模式与 LightRAG 一致（第三方走 Adapter，不侵入核心检索算法）：
- AnythingLLM 的 workspace ≈ CogniGraph 的知识库维度（index_name）
- 文档上传 → embed 进 workspace；workspace chat 返回带引用的 RAG 回答
- 开发者 API：Bearer 认证，POST /v1/workspace/{slug}/chat 等

诚实原则（与 LightRAGRetriever 相同）：
- 未配置 base_url/api_key 或实例不可达 → warnings 记录原因、hits 为空，不伪造命中
- API 返回的引用映射到 UnifiedHit；AnythingLLM 无跨引擎可比分数 → score=None

环境变量：CG_ANYTHINGLLM_BASE_URL / CG_ANYTHINGLLM_API_KEY（不硬编码密钥）。
"""

from __future__ import annotations

import time
from typing import Any

from app.rag.unified import RetrievalRequest, RetrievalResult, UnifiedHit


class AnythingLLMUnavailable(RuntimeError):
    """实例未配置或不可达。调用方据此如实报告 unavailable，而不是伪造空结果。"""


class AnythingLLMClient:
    """AnythingLLM 开发者 API 的薄封装（httpx 同步客户端）。"""

    def __init__(self, base_url: str, api_key: str, timeout: float = 30.0) -> None:
        if not base_url:
            raise AnythingLLMUnavailable("AnythingLLM base_url 未配置（CG_ANYTHINGLLM_BASE_URL）")
        if not api_key:
            raise AnythingLLMUnavailable("AnythingLLM api_key 未配置（CG_ANYTHINGLLM_API_KEY）")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self._session: Any = None

    @classmethod
    def from_env(cls) -> AnythingLLMClient | None:
        """读环境变量构造。未配置返回 None（调用方如实报告 unavailable）。"""
        import os

        base = os.environ.get("CG_ANYTHINGLLM_BASE_URL", "")
        key = os.environ.get("CG_ANYTHINGLLM_API_KEY", "")
        if not base or not key:
            return None
        return cls(base_url=base, api_key=key)

    def _request(self, method: str, path: str, **kwargs) -> dict[str, Any]:
        import httpx

        if self._session is None:
            self._session = httpx.Client(timeout=self.timeout)
        headers = {"Authorization": f"Bearer {self.api_key}", **kwargs.pop("headers", {})}
        resp = self._session.request(method, f"{self.base_url}/api{path}", headers=headers, **kwargs)
        resp.raise_for_status()
        return resp.json()

    # ---- workspace 管理 ----

    def list_workspaces(self) -> list[dict[str, Any]]:
        return self._request("GET", "/v1/workspaces").get("workspaces", [])

    def create_workspace(self, name: str) -> dict[str, Any]:
        return self._request("POST", "/v1/workspace/new", json={"name": name})

    def delete_workspace(self, slug: str) -> dict[str, Any]:
        return self._request("DELETE", f"/v1/workspace/{slug}")

    # ---- 文档 ----

    def upload_document(self, file_path: str) -> dict[str, Any]:
        """上传到 AnythingLLM 文档库（本地路径或已有 URL）。"""
        with open(file_path, "rb") as f:
            fname = file_path.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
            return self._request("POST", "/v1/document/upload", files={"file": (fname, f)})

    def embed_documents(self, slug: str, adds: list[str]) -> dict[str, Any]:
        """把已上传的文档 embed 进 workspace（触发 RAG 索引）。"""
        return self._request("POST", f"/v1/workspace/{slug}/update-embeddings", json={"adds": adds})

    # ---- 问答 ----

    def workspace_chat(self, slug: str, message: str) -> dict[str, Any]:
        """workspace RAG 问答。返回 {textResponse, sources: [{title, chunk}]}。"""
        return self._request("POST", f"/v1/workspace/{slug}/chat", json={"message": message})


class AnythingLLMRetriever:
    """统一检索协议的第三引擎：AnythingLLM workspace RAG。

    only_context 语义：AnythingLLM chat 总是生成回答（无纯检索模式），
    only_context=True 时丢弃 answer 只保留 hits——与协议保持一致。
    """

    name = "anythingllm"

    def __init__(self, client: AnythingLLMClient | None = None) -> None:
        self._client = client

    def _get_client(self) -> AnythingLLMClient:
        if self._client is None:
            self._client = AnythingLLMClient.from_env()
        return self._client  # type: ignore[return-value]

    def retrieve(self, req: RetrievalRequest) -> RetrievalResult:
        warnings: list[str] = []
        result = RetrievalResult(
            query=req.query,
            provider=self.name,
            mode=req.mode,
            hits=[],
            sources=[],
            latency_ms=0,
            trace={"workspace": req.index_name},
            warnings=warnings,
        )
        if req.category or req.document_id:
            warnings.append("anythingllm 查询不支持元数据过滤，filters 已忽略")

        client = self._client
        if client is None:
            client = AnythingLLMClient.from_env()
        if client is None:
            warnings.append("anythingllm unavailable: 未配置 CG_ANYTHINGLLM_BASE_URL / CG_ANYTHINGLLM_API_KEY")
            return result

        t0 = time.perf_counter()
        try:
            out = client.workspace_chat(req.index_name, req.query)
        except Exception as e:  # noqa: BLE001 — 不可达/鉴权失败：如实记录，不伪造命中
            warnings.append(f"anythingllm unavailable: {type(e).__name__}: {str(e)[:200]}")
            return result
        result.latency_ms = int((time.perf_counter() - t0) * 1000)

        answer = out.get("textResponse")
        result.answer = None if req.only_context else answer
        for s in out.get("sources") or []:
            title = s.get("title")
            chunk = s.get("chunk") or ""
            if not chunk and not title:
                continue
            result.hits.append(UnifiedHit(content=chunk, source=title, score=None))
            if title and title not in result.sources:
                result.sources.append(title)
        return result


def register_anythingllm(registry: Any, client: AnythingLLMClient | None = None) -> None:
    """注册进统一检索协议。无配置时也注册——retrieve 时如实 unavailable。"""
    registry.register(AnythingLLMRetriever(client))
