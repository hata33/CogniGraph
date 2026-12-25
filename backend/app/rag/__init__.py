"""RAG Engine：分词、BM25、向量、RRF 融合、检索器、索引器。设计见 docs/modules/04-rag.md。

模块边界：
- bm25 / vector / fusion 是纯算法，不依赖 DB
- indexer 负责持久化；retriever 只依赖内存索引
- service 是唯一对外入口，Agent 工具从这里注册
"""

from app.rag.bm25 import BM25Index
from app.rag.fusion import Hit, build_context, rrf_fuse
from app.rag.retriever import RetrievalConfig, Retriever, phrase_boost_reranker
from app.rag.tokenizer import term_freqs, tokenize
from app.rag.vector import HashingEmbedder, VectorIndex, cosine, default_embedder

__all__ = [
    "BM25Index",
    "HashingEmbedder",
    "Hit",
    "RetrievalConfig",
    "Retriever",
    "VectorIndex",
    "build_context",
    "cosine",
    "default_embedder",
    "phrase_boost_reranker",
    "rrf_fuse",
    "term_freqs",
    "tokenize",
]
