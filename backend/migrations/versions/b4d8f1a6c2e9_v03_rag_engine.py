"""V0.3 · RAG Engine：rag_indexes

Revision ID: b4d8f1a6c2e9
Revises: c3a7e9d21f4b
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op

revision = "b4d8f1a6c2e9"
down_revision = "c3a7e9d21f4b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rag_indexes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("embedder", sa.String(64), nullable=False),
        sa.Column("bm25", sa.JSON(), nullable=False),
        sa.Column("vectors", sa.JSON(), nullable=False),
        sa.Column("meta", sa.JSON(), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("built_at", sa.DateTime(), nullable=False),
        sa.Column("build_ms", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("rag_indexes")
