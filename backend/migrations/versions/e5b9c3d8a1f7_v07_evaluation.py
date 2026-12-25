"""V0.7 · Evaluation System：datasets / experiments

Revision ID: e5b9c3d8a1f7
Revises: b4d8f1a6c2e9
Create Date: 2026-12-25
"""

import sqlalchemy as sa
from alembic import op

revision = "e5b9c3d8a1f7"
down_revision = "b4d8f1a6c2e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evaluation_datasets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("dataset_id", sa.String(32), nullable=False, unique=True, index=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False, server_default="rag"),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("case_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "evaluation_experiments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("experiment_id", sa.String(32), nullable=False, unique=True, index=True),
        sa.Column("dataset_id", sa.String(32), nullable=False, index=True),
        sa.Column("label", sa.String(128), nullable=False),
        sa.Column("target_type", sa.String(16), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("n_cases", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("pass_rate", sa.Double(), nullable=False, server_default="0"),
        sa.Column("mean_score", sa.Double(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("evaluation_experiments")
    op.drop_table("evaluation_datasets")
