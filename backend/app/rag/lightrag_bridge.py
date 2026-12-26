"""LightRAG 源码集成桥接层。

vendor 位置：backend/vendor/lightrag（HKUDS/LightRAG @ 1.5.9，未改动）。
本模块只做三件事：
1. 把 LightRAG 的 LLM/Embedding 接口接到 CogniGraph 的 LLM Gateway 与 rag.vector；
2. 管理实例生命周期（每个索引一个实例，存储走内置 JsonKV/NanoVectorDB/NetworkX）；
3. 提供 ingest / query 两个入口，供 API 路由与 Agent 工具调用。

为什么需要 run_in_executor：Gateway.chat 是同步 httpx 调用，LightRAG 是全异步管道，
用 to_thread 桥接，避免阻塞事件循环。
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
_WORK_DIR = _ROOT / "data" / "lightrag"
_VENDOR = _ROOT / "vendor"
if str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))

# tiktoken BPE 词表离线缓存（内置于 data/tiktoken，离线环境无需联网下载）
os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(_WORK_DIR.parent / "tiktoken"))

from lightrag import LightRAG, QueryParam  # noqa: E402
from lightrag.base import EmbeddingFunc  # noqa: E402

from app.llm.gateway import LLMGateway  # noqa: E402
from app.rag.vector import default_embedder  # noqa: E402

_instances: dict[str, LightRAG] = {}
_lock = threading.Lock()


def _make_llm_func(gateway: LLMGateway):
    async def llm_func(
        prompt: str,
        system_prompt: str | None = None,
        history_messages: list | None = None,
        **kwargs,
    ) -> str:
        if history_messages is None:
            history_messages = []
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.extend(history_messages)
        messages.append({"role": "user", "content": prompt})
        result = await asyncio.to_thread(gateway.chat, messages, task="lightrag", temperature=0.0)
        return result.content

    return llm_func


def _make_embedding_func():
    embedder = default_embedder()
    # HashingEmbedder.dim 是构造后才有值的属性；APIEmbedder 首次调用后更新。
    probe_dim = getattr(embedder, "dim", None)

    async def embed(texts: list[str]) -> list[list[float]]:
        import numpy as np

        return np.array(await asyncio.to_thread(embedder.embed_batch, list(texts)))

    return EmbeddingFunc(
        embedding_dim=probe_dim or 1024,
        max_token_size=8000,
        func=embed,
    )


def get_lightrag(index_name: str = "default") -> LightRAG:
    """按索引名取（懒建）LightRAG 实例。存储全部走内置实现，无外部依赖。"""
    with _lock:
        rag = _instances.get(index_name)
        if rag is None:
            work_dir = _WORK_DIR / index_name
            work_dir.mkdir(parents=True, exist_ok=True)
            rag = LightRAG(
                working_dir=str(work_dir),
                llm_model_func=_make_llm_func(LLMGateway()),
                llm_model_name="cognigraph-gateway",
                embedding_func=_make_embedding_func(),
                chunk_token_size=800,
                chunk_overlap_token_size=120,
            )
            _instances[index_name] = rag
        return rag


async def _ensure_ready(rag: LightRAG) -> None:
    """LightRAG 1.5.x 需要先 initialize_storages()。同一事件循环只初始化一次。"""
    if getattr(rag, "_cognigraph_ready_loop", None) is asyncio.get_running_loop():
        return
    await rag.initialize_storages()
    rag._cognigraph_ready_loop = asyncio.get_running_loop()


async def ingest(rag: LightRAG, text: str, *, doc_id: str | None = None) -> dict[str, Any]:
    """写入并构建图谱索引（切片 → 实体/关系抽取 → 三路索引）。"""
    kwargs: dict[str, Any] = {}
    if doc_id:
        kwargs["ids"] = [doc_id]
        kwargs["file_paths"] = [doc_id]
    await _ensure_ready(rag)
    await rag.ainsert(text, **kwargs)
    return {"inserted": True, "doc_id": doc_id}


async def query(
    rag: LightRAG,
    q: str,
    *,
    mode: str = "hybrid",  # naive / local / global / hybrid / mix
    top_k: int = 6,
    only_context: bool = False,
) -> dict[str, Any]:
    """
    only_context=True：只取检索上下文（不给 LLM 回答），适合 RAG Playground 诊断。
    否则走完整管道：Gateway 生成带引用的回答。
    """
    await _ensure_ready(rag)
    param = QueryParam(mode=mode, top_k=top_k, only_need_context=only_context)
    result = await rag.aquery(q, param=param)
    if only_context:
        return {"query": q, "mode": mode, "context": str(result)}
    content = result if isinstance(result, str) else getattr(result, "content", str(result))
    return {"query": q, "mode": mode, "answer": content}
