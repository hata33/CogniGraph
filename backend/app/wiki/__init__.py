"""LLM Wiki 模块：karpathy-llm-wiki（SKILL.md 契约）的平台化实现。

哲学与 RAG 相反：知识由 LLM「编译」进持续复利的 wiki 文章（raw/ → wiki/），
查询靠 grep 已编译的文章而非检索原始 chunk。Grounding 不变式由 vendor 的
check_evidence.py 机械验证（纯离线、零模型成本）。
"""
