"""中英文混合分词。BM25 和 HashingEmbedder 共用。

策略：
- CJK 字符 → 相邻两字组成 bigram（"资产负债率" → 资产 产负 负债 债率），单字也保留
- 拉丁字母数字 → 小写整词
- 标点、空白 → 分隔

选 bigram 而非词典分词：零依赖、确定性、对新词（企业名、指标名）友好，与 FTS5 的 trigram 思路接近。
"""

from __future__ import annotations

import re
from collections import Counter

_CJK = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
_LATIN = re.compile(r"[A-Za-z0-9_]+")
_SPLIT = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]+|[A-Za-z0-9_]+")


def tokenize(text: str) -> list[str]:
    """返回 token 列表（含重复，BM25 需要词频）。"""
    out: list[str] = []
    for m in _SPLIT.finditer(text or ""):
        seg = m.group(0)
        if _CJK.match(seg[0]):
            if len(seg) == 1:
                out.append(seg)
            for i in range(len(seg) - 1):
                out.append(seg[i : i + 2])
        else:
            out.append(seg.lower())
    return out


def term_freqs(text: str) -> Counter:
    return Counter(tokenize(text))
