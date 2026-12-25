"""评估数据集版本谱系

Revision ID: c9e4b1d6a8f3
Revises: a8d3f2c7e9b4
Create Date: 2026-12-25
"""

import sqlalchemy as sa
from alembic import op

revision = "c9e4b1d6a8f3"
down_revision = "a8d3f2c7e9b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("evaluation_datasets") as batch:
        batch.add_column(sa.Column("parent_dataset_id", sa.String(32), nullable=True))
        batch.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    op.create_index("ix_evaluation_datasets_parent", "evaluation_datasets", ["parent_dataset_id"])


def downgrade() -> None:
    op.drop_index("ix_evaluation_datasets_parent", table_name="evaluation_datasets")
    with op.batch_alter_table("evaluation_datasets") as batch:
        batch.drop_column("version")
        batch.drop_column("parent_dataset_id")
