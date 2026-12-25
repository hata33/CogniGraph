"""向量检索：Embedder 接口 + 两种实现 + 暴力余弦检索。

Embedder：
- HashingEmbedder：feature hashing（token → 固定维度桶，带符号），L2 归一化。
  零依赖、确定性、没密钥也能跑。语义能力弱（本质是词袋），作为 baseline；
  Evaluation 里 EXP-002（关键词）vs EXP-003（混合）的对照就是它。
- APIEmbedder：调 OpenAI 兼容 /v1/embeddings。有密钥时用，接口相同。

向量存储：内存 dict；持久化时存 JSON 列（SQLite）或 pgvector（PG）。
检索：暴力余弦，几千 chunk 够快；万级以上换 HNSW（faiss / pgvector）。
"""

from __future__ import annotations

import hashlib
import math
import os
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.rag.tokenizer import tokenize


class Embedder(Protocol):
    dim: int
    name: str

    def embed(self, text: str) -> list[float]: ...

    def embed_batch(self, texts: list[str]) -> list[list[float]]: ...


@dataclass
class HashingEmbedder:
    """token → sha1 → 桶下标，累加后 L2 归一化。

    同一 token 总是落到同一桶，所以确定性。bigram 让"资产负债率"和"负债"共享一个桶，有一点模糊匹配能力。

    不用带符号 hashing：短 query 对长 doc 时，doc 里大量 query 没有的 token 各带随机符号，
    累加噪声会压过共享 token 的信号，余弦可能为负。全 +1 时碰撞只会高估不会反相，
    对 baseline 更稳。真 embedding（APIEmbedder）没有这个问题。
    """

    dim: int = 256
    name: str = ""

    def __post_init__(self) -> None:
        # name 必须随 dim 变化：indexer 用 name 判断缓存向量是否可复用
        self.name = self.name or f"hashing-{self.dim}"

    def _bucket(self, tok: str) -> int:
        h = hashlib.sha1(tok.encode("utf-8")).digest()
        return int.from_bytes(h[:4], "big") % self.dim

    def embed(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for tok in tokenize(text):
            v[self._bucket(tok)] += 1.0
        norm = math.sqrt(sum(x * x for x in v))
        return [x / norm for x in v] if norm else v

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self.embed(t) for t in texts]


@dataclass
class APIEmbedder:
    """OpenAI 兼容 /v1/embeddings。需要环境变量里有密钥。"""

    model: str = "text-embedding-v3"
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    api_key_env: str = "DASHSCOPE_API_KEY"
    dim: int = 1024
    name: str = f"api:{model}"
    client: httpx.Client | None = None

    def _headers(self) -> dict[str, str]:
        key = os.environ.get(self.api_key_env)
        if not key:
            raise RuntimeError(f"embedding api key not set: {self.api_key_env}")
        return {"Authorization": f"Bearer {key}"}

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        client = self.client or httpx.Client()
        resp = client.post(
            f"{self.base_url.rstrip('/')}/embeddings",
            headers=self._headers(),
            json={"model": self.model, "input": texts},
            timeout=60,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"embedding API HTTP {resp.status_code}: {resp.text[:200]}")
        data = resp.json()["data"]
        data.sort(key=lambda d: d["index"])
        self.dim = len(data[0]["embedding"]) if data else self.dim
        return [d["embedding"] for d in data]

    def embed(self, text: str) -> list[float]:
        return self.embed_batch([text])[0]


def default_embedder() -> Embedder:
    """有密钥用 API，否则 Hashing。"""
    if os.environ.get("DASHSCOPE_API_KEY"):
        return APIEmbedder()
    return HashingEmbedder()


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return dot / (na * nb) if na and nb else 0.0


@dataclass
class VectorIndex:
    """内存向量索引。vectors[id] 与 embedder 维度必须一致。"""

    embedder: Embedder
    vectors: dict[str, list[float]] | None = None

    def __post_init__(self) -> None:
        self.vectors = self.vectors or {}

    def __len__(self) -> int:
        return len(self.vectors)

    def add(self, doc_id: str, text: str) -> list[float]:
        v = self.embedder.embed(text)
        self.vectors[doc_id] = v
        return v

    def add_precomputed(self, doc_id: str, vec: list[float]) -> None:
        if len(vec) != self.embedder.dim:
            raise ValueError(f"vector dim {len(vec)} != embedder dim {self.embedder.dim}")
        self.vectors[doc_id] = vec

    def remove(self, doc_id: str) -> None:
        self.vectors.pop(doc_id, None)

    def search(self, query: str, top_k: int = 10, query_vec: list[float] | None = None) -> list[tuple[str, float]]:
        qv = query_vec or self.embedder.embed(query)
        scored = [(doc_id, cosine(qv, v)) for doc_id, v in self.vectors.items()]
        scored = [(d, s) for d, s in scored if s > 0]
        scored.sort(key=lambda x: (-x[1], x[0]))
        return scored[:top_k]

    def to_dict(self) -> dict[str, Any]:
        return {"embedder": self.embedder.name, "vectors": self.vectors}
