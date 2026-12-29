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
import concurrent.futures
import os
import re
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

_INDEX_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


class _LoopRunner:
    """专用事件循环线程：LightRAG 的全异步管道在同步调用方（Agent 工具、评估
    Target、统一检索协议）下复用同一个循环——_cognigraph_ready_loop 按 loop 缓存，
    循环换了就要重复 initialize_storages，必须收敛到单循环。
    """

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def _ensure(self) -> None:
        with self._lock:
            if self._loop is not None and self._thread is not None and self._thread.is_alive():
                return
            self._loop = asyncio.new_event_loop()
            self._thread = threading.Thread(target=self._loop.run_forever, daemon=True, name="lightrag-runner")
            self._thread.start()

    def submit(self, coro) -> concurrent.futures.Future:
        self._ensure()
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def run(self, coro, timeout: float | None = None):
        """同步调用方：阻塞等待 runner 循环执行完毕。"""
        return self.submit(coro).result(timeout)

    async def run_async(self, coro):
        """async 调用方：把执行交给 runner 循环，不占用 FastAPI 事件循环。"""
        return await asyncio.wrap_future(self.submit(coro))

    def shutdown(self, timeout: float = 10.0) -> None:
        with self._lock:
            loop, thread = self._loop, self._thread
            self._loop, self._thread = None, None
        if loop is not None:
            loop.call_soon_threadsafe(loop.stop)
        if thread is not None:
            thread.join(timeout=timeout)


_runner = _LoopRunner()


def run_sync(coro, timeout: float | None = None):
    """同步入口（Agent 工具 / Evaluation Target / 统一检索协议）。"""
    return _runner.run(coro, timeout=timeout)


async def run_on_worker(coro):
    """异步入口（FastAPI 路由）：统一在 runner 循环上执行 LightRAG。"""
    return await _runner.run_async(coro)


def _check_index_name(index_name: str) -> str:
    """index_name 直接拼进文件系统路径，必须白名单校验（防 ../ 路径越界）。"""
    if not _INDEX_NAME.match(index_name):
        raise ValueError(f"invalid index_name: {index_name!r} (allowed: [a-zA-Z0-9_-], 1-64 chars)")
    return index_name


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


# 存储后端预设：CG_LIGHTRAG_STORAGE 选择。默认本地文件（零依赖），postgres
# 用于多实例部署（vendor/lightrag/kg/postgres_impl.py，读 POSTGRES_* 环境变量）。
_STORAGE_BACKENDS: dict[str, dict[str, str]] = {
    "local": {
        "kv_storage": "JsonKVStorage",
        "vector_storage": "NanoVectorDBStorage",
        "graph_storage": "NetworkXStorage",
        "doc_status_storage": "JsonDocStatusStorage",
    },
    "postgres": {
        "kv_storage": "PGKVStorage",
        "vector_storage": "PGVectorStorage",
        "graph_storage": "PGGraphStorage",
        "doc_status_storage": "PGDocStatusStorage",
    },
}


def _storage_backend() -> dict[str, str]:
    import os

    name = os.environ.get("CG_LIGHTRAG_STORAGE", "local")
    backend = _STORAGE_BACKENDS.get(name)
    if backend is None:
        raise ValueError(f"unknown LightRAG storage backend: {name!r} (allowed: {sorted(_STORAGE_BACKENDS)})")
    return backend


def get_lightrag(index_name: str = "default") -> LightRAG:
    """按索引名取（懒建）LightRAG 实例。

    存储后端由 CG_LIGHTRAG_STORAGE 选择：
    - local（默认）：JsonKV/NanoVectorDB/NetworkX 本地文件——零依赖单进程。
      多进程部署时各进程持有独立缓存，写不一致。
    - postgres：四种存储全进一个 PG 库（KV/向量[pgvector]/图[Apache AGE]/文档
      状态），连接参数读 POSTGRES_* 环境变量（见 deploy/compose.lightrag.yaml）。
      workspace 取索引名——同一库多索引数据隔离。
    """
    _check_index_name(index_name)
    with _lock:
        rag = _instances.get(index_name)
        if rag is None:
            work_dir = _WORK_DIR / index_name
            work_dir.mkdir(parents=True, exist_ok=True)
            storage = _storage_backend()
            rag = LightRAG(
                working_dir=str(work_dir),
                llm_model_func=_make_llm_func(LLMGateway()),
                llm_model_name="cognigraph-gateway",
                embedding_func=_make_embedding_func(),
                chunk_token_size=800,
                chunk_overlap_token_size=120,
                workspace=index_name,
                **storage,
            )
            _instances[index_name] = rag
        return rag


def drop_instance(index_name: str) -> None:
    """丢弃缓存实例（构建失败后重试用：新实例以当前 Gateway 重建）。

    必须先 finalize_storages 再摘除：LightRAG 1.5.9 的存储命名空间是进程级注册表，
    只摘缓存不释放会把命名空间留在 LIVE 状态，之后任何新 working_dir 的实例
    初始化都会 SharedNamespaceBackingConflictError。
    """
    _check_index_name(index_name)
    with _lock:
        rag = _instances.pop(index_name, None)
    if rag is None:
        return
    try:
        run_sync(rag.finalize_storages(), timeout=60)
    except Exception:  # noqa: BLE001 — 释放尽力而为，实例已从缓存移除
        pass


async def aclose() -> None:
    """释放全部实例的存储资源。在 runner 循环上执行（存储句柄归它所有）。"""
    for name, rag in list(_instances.items()):
        try:
            await rag.finalize_storages()
        except Exception:  # noqa: BLE001 — 关闭阶段尽力而为，不中断其余实例
            pass
        _instances.pop(name, None)


def drop_all_instances() -> None:
    """丢弃全部缓存实例（测试隔离用；逐个走 drop_instance 的 finalize 语义）。"""
    for name in list(_instances):
        drop_instance(name)


def close_sync() -> None:
    """进程退出入口（FastAPI shutdown）：释放存储后停掉 runner 循环。幂等。"""
    try:
        _runner.run(aclose(), timeout=30)
    except Exception:  # noqa: BLE001
        pass
    finally:
        _runner.shutdown()


async def _ensure_ready(rag: LightRAG) -> None:
    """LightRAG 1.5.x 需要先 initialize_storages()。同一事件循环只初始化一次。"""
    if getattr(rag, "_cognigraph_ready_loop", None) is asyncio.get_running_loop():
        return
    await rag.initialize_storages()
    rag._cognigraph_ready_loop = asyncio.get_running_loop()


async def ingest(rag: LightRAG, text: str, *, doc_id: str | None = None) -> dict[str, Any]:
    """写入并构建图谱索引（切片 → 实体/关系抽取 → 三路索引）。

    诚实性：LightRAG 管道内部捕获 LLM 失败（只记日志），ainsert 不向调用方抛错；
    因此写入后必须回查 doc_status——status=failed 时抛 RuntimeError，
    让 graph_index 与 API 层能如实报告构建失败。
    """
    kwargs: dict[str, Any] = {}
    if doc_id:
        kwargs["ids"] = [doc_id]
        kwargs["file_paths"] = [doc_id]
    await _ensure_ready(rag)
    await rag.ainsert(text, **kwargs)
    if doc_id:
        row = await rag.doc_status.get_by_id(doc_id)
        status = (row or {}).get("status") if isinstance(row, dict) else getattr(row, "status", None)
        if str(getattr(status, "value", status)) == "failed":
            raise RuntimeError(f"lightrag pipeline failed for doc {doc_id}")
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


async def query_data(rag: LightRAG, q: str, *, mode: str = "hybrid", top_k: int = 6) -> dict[str, Any]:
    """结构化检索（aquery_data）：chunks / entities / relationships / references，不调生成 LLM。

    1.5.9 返回信封结构 {"status", "message", "data": {...}, "metadata"}——这里解包 data
    并保留 metadata（keywords / processing_info，评估与诊断用）。失败原样向上抛
    （由调用方决定记 warning 还是断言）。
    """
    await _ensure_ready(rag)
    param = QueryParam(mode=mode, top_k=top_k)
    out = await rag.aquery_data(q, param=param)
    if isinstance(out, dict) and isinstance(out.get("data"), dict):
        payload: dict[str, Any] = dict(out["data"])
        payload["metadata"] = out.get("metadata") or {}
        payload["status"] = out.get("status")
        return payload
    return out if isinstance(out, dict) else {"chunks": [], "entities": [], "relationships": [], "references": []}


async def query_answer(rag: LightRAG, q: str, *, mode: str = "hybrid", top_k: int = 6) -> str:
    """完整问答（aquery）：LightRAG 管道内检索 + Gateway 生成。"""
    await _ensure_ready(rag)
    param = QueryParam(mode=mode, top_k=top_k)
    result = await rag.aquery(q, param=param)
    return result if isinstance(result, str) else getattr(result, "content", str(result))
