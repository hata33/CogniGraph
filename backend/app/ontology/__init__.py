"""Ontology Studio 领域模块：元模型、校验器、规则引擎、审计、服务层。

模块边界：其他模块通过 `app.ontology.service` / `app.ontology.audit` 访问，
不直接查这里的表（ADR-001）。
"""

from app.ontology import audit  # noqa: F401,E402 — 确保 RuleEvaluation 模型注册进 Base.metadata
