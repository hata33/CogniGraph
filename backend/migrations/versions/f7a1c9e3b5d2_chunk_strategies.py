"""chunk 策略列：chunk_kind / parent_id（父子分块、语义切分）

Revision ID: f7a1c9e3b5d2
Revises: e5b9c3d8a1f7
Create Date: 2026-12-25
"""

import sqlalchemy as sa
from alembic import op

revision = "f7a1c9e3b5d2"
down_revision = "e5b9c3d8a1f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("document_chunks") as batch:
        batch.add_column(sa.Column("chunk_kind", sa.String(16), nullable=False, server_default="window"))
        batch.add_column(sa.Column("parent_id", sa.Integer(), nullable=True))
    op.create_index("ix_document_chunks_parent_id", "document_chunks", ["parent_id"])
    # FK 用独立 batch 约束步骤（SQLite 不支持 ALTER ADD CONSTRAINT）
    with op.batch_alter_table("document_chunks") as batch:
        batch.create_foreign_key(
            "fk_document_chunks_parent_id", "document_chunks", ["parent_id"], ["id"], ondelete="CASCADE"
        )


def downgrade() -> None:
    with op.batch_alter_table("document_chunks") as batch:
        batch.drop_constraint("fk_document_chunks_parent_id", type_="foreignkey")
    op.drop_index("ix_document_chunks_parent_id", table_name="document_chunks")
    with op.batch_alter_table("document_chunks") as batch:
        batch.drop_column("parent_id")
        batch.drop_column("chunk_kind")
