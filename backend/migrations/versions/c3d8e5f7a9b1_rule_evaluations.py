"""rule_evaluations audit table

Revision ID: c3d8e5f7a9b1
Revises: e91fc7a420bd
Create Date: 2026-12-29
"""

import sqlalchemy as sa
from alembic import op

revision = "c3d8e5f7a9b1"
down_revision = "e91fc7a420bd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rule_evaluations",
        sa.ForeignKeyConstraint(["version_id"], ["ontology_versions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["instance_id"], ["ontology_instances.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["rule_id"], ["rules.id"], ondelete="CASCADE"),
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("batch_id", sa.String(32), nullable=False, index=True),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("instance_id", sa.Integer(), nullable=True),
        sa.Column("instance_name", sa.String(256), nullable=False),
        sa.Column("rule_id", sa.Integer(), sa.ForeignKey("rules.id", ondelete="CASCADE"), nullable=True),
        sa.Column("rule_code", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("facts_used", sa.JSON(), nullable=False),
        sa.Column("missing_attrs", sa.JSON(), nullable=False),
        sa.Column("rule_snapshot", sa.JSON(), nullable=False),
        sa.Column("label", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_rule_eval_batch", "rule_evaluations", ["batch_id"])


def downgrade() -> None:
    op.drop_index("ix_rule_eval_batch", table_name="rule_evaluations")
    op.drop_table("rule_evaluations")
