"""Okapi BM25，纯 Python，零依赖。

score(q, d) = Σ_t IDF(t) · (f(t,d) · (k1+1)) / (f(t,d) + k1 · (1-b + b·|d|/avgdl))
IDF(t)     = ln(1 + (N - n(t) + 0.5) / (n(t) + 0.5))        （Lucene 变体，非负）

可替换：PG 用 tsvector + ts_rank，或 Elasticsearch。接口保持 add / remove / search 不变。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from app.rag.tokenizer import term_freqs


@dataclass
class _Doc:
    id: str
    tf: dict[str, int]
    length: int


@dataclass
class BM25Index:
    k1: float = 1.5
    b: float = 0.75
    _docs: dict[str, _Doc] = field(default_factory=dict)
    _df: dict[str, int] = field(default_factory=dict)  # document frequency
    _total_len: int = 0

    def __len__(self) -> int:
        return len(self._docs)

    @property
    def avgdl(self) -> float:
        return self._total_len / len(self._docs) if self._docs else 0.0

    def add(self, doc_id: str, text: str) -> None:
        if doc_id in self._docs:
            self.remove(doc_id)
        tf = term_freqs(text)
        d = _Doc(id=doc_id, tf=dict(tf), length=sum(tf.values()))
        self._docs[doc_id] = d
        self._total_len += d.length
        for t in tf:
            self._df[t] = self._df.get(t, 0) + 1

    def remove(self, doc_id: str) -> None:
        d = self._docs.pop(doc_id, None)
        if not d:
            return
        self._total_len -= d.length
        for t in d.tf:
            self._df[t] -= 1
            if self._df[t] <= 0:
                del self._df[t]

    def _idf(self, t: str) -> float:
        n = self._df.get(t, 0)
        N = len(self._docs)
        return math.log(1 + (N - n + 0.5) / (n + 0.5))

    def score(self, query: str, doc_id: str) -> float:
        d = self._docs.get(doc_id)
        if not d:
            return 0.0
        avgdl = self.avgdl or 1.0
        s = 0.0
        for t in set(term_freqs(query)):
            f = d.tf.get(t)
            if not f:
                continue
            s += self._idf(t) * (f * (self.k1 + 1)) / (f + self.k1 * (1 - self.b + self.b * d.length / avgdl))
        return s

    def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
        scored = [(doc_id, self.score(query, doc_id)) for doc_id in self._docs]
        scored = [(d, s) for d, s in scored if s > 0]
        scored.sort(key=lambda x: (-x[1], x[0]))
        return scored[:top_k]

    def to_dict(self) -> dict[str, Any]:
        return {"k1": self.k1, "b": self.b, "docs": {k: v.__dict__ for k, v in self._docs.items()}, "df": self._df}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> BM25Index:
        idx = cls(k1=d["k1"], b=d["b"])
        idx._docs = {k: _Doc(**v) for k, v in d["docs"].items()}
        idx._df = dict(d["df"])
        idx._total_len = sum(v.length for v in idx._docs.values())
        return idx
