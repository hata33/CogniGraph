"""V0.2 · Agent Runtime：runs / checkpoints / events

Revision ID: c3a7e9d21f4b
Revises: 8f2c4a1b7d3e
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op

revision = "c3a7e9d21f4b"
down_revision = "8f2c4a1b7d3e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.String(32), nullable=False, unique=True, index=True),
        sa.Column("task", sa.Text(), nullable=False),
        sa.Column("agent_name", sa.String(64), nullable=False, server_default="default"),
        sa.Column("status", sa.String(32), nullable=False, index=True),
        sa.Column("iteration", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("final_content", sa.Text()),
        sa.Column("error", sa.Text()),
        sa.Column("usage", sa.JSON(), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "agent_checkpoints",
        sa.Column("run_id", sa.String(32), nullable=False, primary_key=True),
        sa.Column("iteration", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "agent_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.String(32), nullable=False, index=True),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(32), nullable=False, index=True),
        sa.Column("iteration", sa.Integer()),
        sa.Column("parent", sa.String(32)),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("ts", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("agent_events")
    op.drop_table("agent_checkpoints")
    op.drop_table("agent_runs")
