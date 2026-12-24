"""阶段 2 · 本体元模型

Revision ID: 8f2c4a1b7d3e
Revises: 27ad0edc68e5
Create Date: 2026-12-24

事实 / 关系 / 规则三类知识分开建模；Capability 作为可执行知识的一等对象；Evidence 可追溯。
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "8f2c4a1b7d3e"
down_revision = "27ad0edc68e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ontologies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False, unique=True),
        sa.Column("slug", sa.String(64), nullable=False, unique=True),
        sa.Column("description", sa.Text()),
        sa.Column("domain", sa.String(64)),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "ontology_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "ontology_id", sa.Integer(), sa.ForeignKey("ontologies.id", ondelete="CASCADE"), nullable=False, index=True
        ),
        sa.Column("version_label", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft", index=True),
        sa.Column("parent_version_id", sa.Integer(), sa.ForeignKey("ontology_versions.id", ondelete="SET NULL")),
        sa.Column("notes", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("published_at", sa.DateTime()),
        sa.Column("published_by", sa.String(64)),
        sa.Column("created_by", sa.String(64)),
        sa.UniqueConstraint("ontology_id", "version_label", name="uq_ontology_version_label"),
    )

    op.create_table(
        "evidence",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("version_id", sa.Integer(), sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"), index=True),
        sa.Column("document_id", sa.Integer(), sa.ForeignKey("documents.id", ondelete="SET NULL")),
        sa.Column("chunk_id", sa.Integer(), sa.ForeignKey("document_chunks.id", ondelete="SET NULL")),
        sa.Column("page_number", sa.Integer()),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("extraction_method", sa.String(32), nullable=False),
        sa.Column("confidence", sa.Float()),
        sa.Column("review_status", sa.String(16), nullable=False, server_default="pending", index=True),
        sa.Column("reviewed_by", sa.String(64)),
        sa.Column("reviewed_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "concepts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "version_id",
            sa.Integer(),
            sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("slug", sa.String(64), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("evidence_id", sa.Integer(), sa.ForeignKey("evidence.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("kind", sa.String(32), nullable=False, server_default="entity"),
        sa.Column("parent_id", sa.Integer(), sa.ForeignKey("concepts.id", ondelete="SET NULL")),
        sa.Column("color", sa.String(16)),
        sa.UniqueConstraint("version_id", "slug", name="uq_concept_slug"),
    )

    op.create_table(
        "attributes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "version_id",
            sa.Integer(),
            sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "concept_id", sa.Integer(), sa.ForeignKey("concepts.id", ondelete="CASCADE"), nullable=False, index=True
        ),
        sa.Column("slug", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("datatype", sa.String(16), nullable=False, server_default="string"),
        sa.Column("unit", sa.String(32)),
        sa.Column("required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("enum_values", sa.JSON()),
        sa.Column("min_value", sa.Float()),
        sa.Column("max_value", sa.Float()),
        sa.Column("evidence_id", sa.Integer(), sa.ForeignKey("evidence.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("concept_id", "slug", name="uq_attribute_slug"),
    )

    op.create_table(
        "semantic_terms",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "version_id",
            sa.Integer(),
            sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "concept_id", sa.Integer(), sa.ForeignKey("concepts.id", ondelete="CASCADE"), nullable=False, index=True
        ),
        sa.Column("term", sa.String(128), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False, server_default="alias"),
        sa.Column("scope_note", sa.Text()),
        sa.Column("evidence_id", sa.Integer(), sa.ForeignKey("evidence.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "relations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "version_id",
            sa.Integer(),
            sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("slug", sa.String(64), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("evidence_id", sa.Integer(), sa.ForeignKey("evidence.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("kind", sa.String(32), nullable=False, server_default="generic"),
        sa.Column("domain_id", sa.Integer(), sa.ForeignKey("concepts.id", ondelete="SET NULL")),
        sa.Column("range_id", sa.Integer(), sa.ForeignKey("concepts.id", ondelete="SET NULL")),
        sa.Column("inverse_of_id", sa.Integer(), sa.ForeignKey("relations.id", ondelete="SET NULL")),
        sa.Column("min_cardinality", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_cardinality", sa.Integer()),
        sa.Column("confidence", sa.Float()),
        sa.UniqueConstraint("version_id", "slug", name="uq_relation_slug"),
    )

    op.create_table(
        "constraints",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "version_id",
            sa.Integer(),
            sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("slug", sa.String(64), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("evidence_id", sa.Integer(), sa.ForeignKey("evidence.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("concept_id", sa.Integer(), sa.ForeignKey("concepts.id", ondelete="CASCADE"), index=True),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False, server_default="error"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("version_id", "slug", name="uq_constraint_slug"),
    )

    op.create_table(
        "rules",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "version_id",
            sa.Integer(),
            sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("slug", sa.String(64), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("evidence_id", sa.Integer(), sa.ForeignKey("evidence.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False, server_default="threshold"),
        sa.Column("when", sa.JSON(), nullable=False),
        sa.Column("then", sa.JSON(), nullable=False),
        sa.Column("scope", sa.JSON(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("version_id", "slug", name="uq_rule_slug"),
    )

    op.create_table(
        "capabilities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "version_id",
            sa.Integer(),
            sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("slug", sa.String(64), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("evidence_id", sa.Integer(), sa.ForeignKey("evidence.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("inputs", sa.JSON(), nullable=False),
        sa.Column("outputs", sa.JSON(), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("depends_on_rules", sa.JSON(), nullable=False),
        sa.Column("depends_on_concepts", sa.JSON(), nullable=False),
        sa.UniqueConstraint("version_id", "slug", name="uq_capability_slug"),
    )

    op.create_table(
        "ontology_instances",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "version_id",
            sa.Integer(),
            sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "concept_id", sa.Integer(), sa.ForeignKey("concepts.id", ondelete="CASCADE"), nullable=False, index=True
        ),
        sa.Column("external_id", sa.String(128)),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("attributes", sa.JSON(), nullable=False),
        sa.Column("valid_from", sa.DateTime()),
        sa.Column("valid_to", sa.DateTime()),
        sa.Column("evidence_id", sa.Integer(), sa.ForeignKey("evidence.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("version_id", "concept_id", "external_id", name="uq_instance_external_id"),
    )

    op.create_table(
        "instance_relations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "version_id",
            sa.Integer(),
            sa.ForeignKey("ontology_versions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("relation_id", sa.Integer(), sa.ForeignKey("relations.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "source_id",
            sa.Integer(),
            sa.ForeignKey("ontology_instances.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "target_id",
            sa.Integer(),
            sa.ForeignKey("ontology_instances.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("kind", sa.String(16), nullable=False, server_default="observed"),
        sa.Column("confidence", sa.Float()),
        sa.Column("evidence_id", sa.Integer(), sa.ForeignKey("evidence.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    for t in (
        "instance_relations",
        "ontology_instances",
        "capabilities",
        "rules",
        "constraints",
        "relations",
        "semantic_terms",
        "attributes",
        "concepts",
        "evidence",
        "ontology_versions",
        "ontologies",
    ):
        op.drop_table(t)
