"""阶段 2 · 本体元模型。设计见 docs/modules/02-ontology.md。

三类知识分开建模：
- 事实：OntologyInstance / InstanceRelation（kind=observed）
- 关系：Relation（含 causal_hypothesis 传导假设）
- 规则：Rule（确定性条件树）+ Constraint（实例约束）
Capability 是"可执行知识"的载体，把规则、工具、LLM 步骤编排成可复用能力。
"""

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, relationship

from app.core.db import Base
from app.ontology.constants import (  # noqa: F401 — re-export，保持 app.ontology.models.X 的既有引用
    ATTRIBUTE_DATATYPES,
    CONCEPT_KINDS,
    CONSTRAINT_TYPES,
    INSTANCE_RELATION_KINDS,
    RELATION_KINDS,
    REVIEW_ACCEPTED,
    REVIEW_PENDING,
    REVIEW_REJECTED,
    RULE_OPERATORS,
    VERSION_ARCHIVED,
    VERSION_DRAFT,
    VERSION_PUBLISHED,
)


def _ts():
    return mapped_column(DateTime, server_default=func.now())


class Ontology(Base):
    """一个领域本体（如「投资企业管理」）。一个本体多个版本。"""

    __tablename__ = "ontologies"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    domain: Mapped[str | None] = mapped_column(String(64))  # 领域插件标识，如 investment / supply_chain
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    versions: Mapped[list["OntologyVersion"]] = relationship(back_populates="ontology", cascade="all, delete-orphan")


class OntologyVersion(Base):
    """本体版本。draft 可改，published 只读不可变，archived 归档。"""

    __tablename__ = "ontology_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    ontology_id: Mapped[int] = mapped_column(ForeignKey("ontologies.id", ondelete="CASCADE"), index=True)
    version_label: Mapped[str] = mapped_column(String(32))  # 1.0.0
    status: Mapped[str] = mapped_column(String(16), default=VERSION_DRAFT, index=True)
    parent_version_id: Mapped[int | None] = mapped_column(ForeignKey("ontology_versions.id", ondelete="SET NULL"))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    published_by: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[str | None] = mapped_column(String(64))

    __table_args__ = (UniqueConstraint("ontology_id", "version_label", name="uq_ontology_version_label"),)

    ontology: Mapped[Ontology] = relationship(back_populates="versions")

    # 便捷访问（都按 version_id 过滤）
    concepts: Mapped[list["Concept"]] = relationship(
        back_populates="version", cascade="all, delete-orphan", foreign_keys="Concept.version_id"
    )


class Evidence(Base):
    """证据：候选对象的来源。AI 抽取的每个概念/关系/规则/能力都挂一条。"""

    __tablename__ = "evidence"

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int | None] = mapped_column(ForeignKey("ontology_versions.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    chunk_id: Mapped[int | None] = mapped_column(ForeignKey("document_chunks.id", ondelete="SET NULL"))
    page_number: Mapped[int | None] = mapped_column(Integer)
    source_text: Mapped[str] = mapped_column(Text)
    extraction_method: Mapped[str] = mapped_column(String(32))  # llm / manual / rule / computed
    confidence: Mapped[float | None] = mapped_column(Float)
    review_status: Mapped[str] = mapped_column(String(16), default=REVIEW_PENDING, index=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(64))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = _ts()


class _Versioned:
    """所有本体元素的公共列。

    带 ForeignKey 的列在 mixin 上必须用 declared_attr.column，否则 SQLAlchemy 复制到子类时会丢掉 FK。
    """

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    slug: Mapped[str] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    @declared_attr
    def version_id(cls) -> Mapped[int]:
        return mapped_column(ForeignKey("ontology_versions.id", ondelete="CASCADE"), index=True)

    @declared_attr
    def evidence_id(cls) -> Mapped[int | None]:
        return mapped_column(ForeignKey("evidence.id", ondelete="SET NULL"))

    @declared_attr
    def evidence(cls) -> Mapped[Evidence | None]:
        return relationship(foreign_keys=lambda: [cls.evidence_id])


class Concept(Base, _Versioned):
    """概念（类）。kind 给 Agent 提示"这是什么类型的东西"。"""

    __tablename__ = "concepts"
    __table_args__ = (UniqueConstraint("version_id", "slug", name="uq_concept_slug"),)

    kind: Mapped[str] = mapped_column(String(32), default="entity")
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("concepts.id", ondelete="SET NULL"))
    color: Mapped[str | None] = mapped_column(String(16))  # 前端图编辑器用

    version: Mapped[OntologyVersion] = relationship(back_populates="concepts", foreign_keys="Concept.version_id")
    attributes: Mapped[list["Attribute"]] = relationship(back_populates="concept", cascade="all, delete-orphan")
    terms: Mapped[list["SemanticTerm"]] = relationship(back_populates="concept", cascade="all, delete-orphan")


class Attribute(Base):
    """属性。datatype + unit 解决统计口径：营业收入(万元, 累计) vs 营业收入(元, 本期)。"""

    __tablename__ = "attributes"
    __table_args__ = (UniqueConstraint("concept_id", "slug", name="uq_attribute_slug"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("ontology_versions.id", ondelete="CASCADE"), index=True)
    concept_id: Mapped[int] = mapped_column(ForeignKey("concepts.id", ondelete="CASCADE"), index=True)
    slug: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str | None] = mapped_column(Text)
    datatype: Mapped[str] = mapped_column(String(16), default="string")
    unit: Mapped[str | None] = mapped_column(String(32))
    required: Mapped[bool] = mapped_column(Boolean, default=False)
    enum_values: Mapped[list | None] = mapped_column(JSON, nullable=True)
    min_value: Mapped[float | None] = mapped_column(Float)
    max_value: Mapped[float | None] = mapped_column(Float)
    evidence_id: Mapped[int | None] = mapped_column(ForeignKey("evidence.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = _ts()

    concept: Mapped[Concept] = relationship(back_populates="attributes")


class SemanticTerm(Base):
    """术语/别名/口径说明。「营业收入」「主营业务收入」「销售收入」的关系写在这里。"""

    __tablename__ = "semantic_terms"

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("ontology_versions.id", ondelete="CASCADE"), index=True)
    concept_id: Mapped[int] = mapped_column(ForeignKey("concepts.id", ondelete="CASCADE"), index=True)
    term: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(32), default="alias")  # alias / synonym / abbreviation / calc_scope
    scope_note: Mapped[str | None] = mapped_column(Text)  # 口径说明：年度/月度、是否含税等
    evidence_id: Mapped[int | None] = mapped_column(ForeignKey("evidence.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = _ts()

    concept: Mapped[Concept] = relationship(back_populates="terms")


class Relation(Base, _Versioned):
    """关系类型。kind=causal_hypothesis 是业务传导假设，不等于因果；用 confidence 标注。"""

    __tablename__ = "relations"
    __table_args__ = (UniqueConstraint("version_id", "slug", name="uq_relation_slug"),)

    kind: Mapped[str] = mapped_column(String(32), default="generic")
    domain_id: Mapped[int | None] = mapped_column(ForeignKey("concepts.id", ondelete="SET NULL"))
    range_id: Mapped[int | None] = mapped_column(ForeignKey("concepts.id", ondelete="SET NULL"))
    inverse_of_id: Mapped[int | None] = mapped_column(ForeignKey("relations.id", ondelete="SET NULL"))
    min_cardinality: Mapped[int] = mapped_column(Integer, default=0)
    max_cardinality: Mapped[int | None] = mapped_column(Integer)  # None = 不限
    confidence: Mapped[float | None] = mapped_column(Float)

    version: Mapped[OntologyVersion] = relationship(foreign_keys="Relation.version_id")


class Constraint(Base, _Versioned):
    """实例约束，SHACL 思路。spec 是按 type 不同而不同的 JSON。"""

    __tablename__ = "constraints"
    __table_args__ = (UniqueConstraint("version_id", "slug", name="uq_constraint_slug"),)

    type: Mapped[str] = mapped_column(String(32))
    concept_id: Mapped[int | None] = mapped_column(ForeignKey("concepts.id", ondelete="CASCADE"), index=True)
    spec: Mapped[dict] = mapped_column(JSON, default=dict)
    severity: Mapped[str] = mapped_column(String(16), default="error")  # error / warning
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    version: Mapped[OntologyVersion] = relationship(foreign_keys="Constraint.version_id")


class Rule(Base, _Versioned):
    """业务规则。when/then 为 JSON，确定性执行，不走 LLM。"""

    __tablename__ = "rules"
    __table_args__ = (UniqueConstraint("version_id", "slug", name="uq_rule_slug"),)

    code: Mapped[str] = mapped_column(String(64))  # FINANCIAL_RISK_001
    kind: Mapped[str] = mapped_column(String(32), default="threshold")  # threshold / composite / propagation
    when: Mapped[dict] = mapped_column(JSON, default=dict)
    then: Mapped[dict] = mapped_column(JSON, default=dict)
    scope: Mapped[dict] = mapped_column(JSON, default=dict)  # {"concept": "Enterprise", "industry": [...]}
    priority: Mapped[int] = mapped_column(Integer, default=100)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    version: Mapped[OntologyVersion] = relationship(foreign_keys="Rule.version_id")


class Capability(Base, _Versioned):
    """可执行知识：把规则、工具、LLM 步骤编排为可被 Agent 复用的业务能力。阶段 2 只校验结构，阶段 4 执行。"""

    __tablename__ = "capabilities"
    __table_args__ = (UniqueConstraint("version_id", "slug", name="uq_capability_slug"),)

    inputs: Mapped[list] = mapped_column(JSON, default=list)
    outputs: Mapped[list] = mapped_column(JSON, default=list)
    steps: Mapped[list] = mapped_column(JSON, default=list)
    depends_on_rules: Mapped[list] = mapped_column(JSON, default=list)  # rule slugs
    depends_on_concepts: Mapped[list] = mapped_column(JSON, default=list)  # concept slugs

    version: Mapped[OntologyVersion] = relationship(foreign_keys="Capability.version_id")


class OntologyInstance(Base):
    """实例（事实）。attributes 按 Concept 的 Attribute 定义校验；valid_from/to 是事实有效时间。"""

    __tablename__ = "ontology_instances"

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("ontology_versions.id", ondelete="CASCADE"), index=True)
    concept_id: Mapped[int] = mapped_column(ForeignKey("concepts.id", ondelete="CASCADE"), index=True)
    external_id: Mapped[str | None] = mapped_column(String(128))  # 对接业务系统的主键
    name: Mapped[str] = mapped_column(String(256))
    attributes: Mapped[dict] = mapped_column(JSON, default=dict)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime)
    evidence_id: Mapped[int | None] = mapped_column(ForeignKey("evidence.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("version_id", "concept_id", "external_id", name="uq_instance_external_id"),)

    evidence: Mapped[Evidence | None] = relationship(foreign_keys=[evidence_id])
    concept: Mapped[Concept] = relationship(foreign_keys=[concept_id])


class InstanceRelation(Base):
    """实例间关系。kind 区分：observed（文档观察到）/ hypothesis（传导假设）/ derived（计算得出）。"""

    __tablename__ = "instance_relations"

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("ontology_versions.id", ondelete="CASCADE"), index=True)
    relation_id: Mapped[int] = mapped_column(ForeignKey("relations.id", ondelete="CASCADE"))
    source_id: Mapped[int] = mapped_column(ForeignKey("ontology_instances.id", ondelete="CASCADE"), index=True)
    target_id: Mapped[int] = mapped_column(ForeignKey("ontology_instances.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16), default="observed")
    confidence: Mapped[float | None] = mapped_column(Float)
    evidence_id: Mapped[int | None] = mapped_column(ForeignKey("evidence.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = _ts()

    evidence: Mapped[Evidence | None] = relationship(foreign_keys=[evidence_id])
    source: Mapped[OntologyInstance] = relationship(foreign_keys=[source_id])
    target: Mapped[OntologyInstance] = relationship(foreign_keys=[target_id])
