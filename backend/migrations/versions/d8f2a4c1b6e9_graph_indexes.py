"""V0.8 图谱索引状态表：graph_indexes / graph_index_documents

Revision ID: d8f2a4c1b6e9
Revises: c9e4b1d6a8f3
Create Date: 2026-12-27
"""

import sqlalchemy as sa
from alembic import op

revision = "d8f2a4c1b6e9"
down_revision = "c9e4b1d6a8f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "graph_indexes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("generation", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("embedder", sa.String(128), nullable=True),
        sa.Column("embedding_dim", sa.Integer(), nullable=True),
        sa.Column("doc_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("build_started_at", sa.DateTime(), nullable=True),
        sa.Column("build_finished_at", sa.DateTime(), nullable=True),
        sa.Column("build_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("ix_graph_indexes_name", "graph_indexes", ["name"], unique=True)
    op.create_index("ix_graph_indexes_status", "graph_indexes", ["status"])

    op.create_table(
        "graph_index_documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("index_name", sa.String(64), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("lightrag_doc_id", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("built_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("index_name", "document_id", name="uq_graph_doc"),
    )
    op.create_index("ix_graph_index_documents_index_name", "graph_index_documents", ["index_name"])
    op.create_index("ix_graph_index_documents_document_id", "graph_index_documents", ["document_id"])


def downgrade() -> None:
    op.drop_index("ix_graph_index_documents_document_id", table_name="graph_index_documents")
    op.drop_index("ix_graph_index_documents_index_name", table_name="graph_index_documents")
    op.drop_table("graph_index_documents")
    op.drop_index("ix_graph_indexes_status", table_name="graph_indexes")
    op.drop_index("ix_graph_indexes_name", table_name="graph_indexes")
    op.drop_table("graph_indexes")
