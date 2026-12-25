"""V0.5 · Agent Memory：agent_memories

Revision ID: a8d3f2c7e9b4
Revises: f7a1c9e3b5d2
Create Date: 2026-12-25
"""

import sqlalchemy as sa
from alembic import op

revision = "a8d3f2c7e9b4"
down_revision = "f7a1c9e3b5d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_memories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("memory_id", sa.String(32), nullable=False, unique=True, index=True),
        sa.Column("kind", sa.String(16), nullable=False, server_default="fact"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("run_id", sa.String(32), index=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("agent_memories")
