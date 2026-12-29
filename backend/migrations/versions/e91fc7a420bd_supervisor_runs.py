"""Persist team checkpoints independently from individual agent runs."""

import sqlalchemy as sa
from alembic import op

revision = "e91fc7a420bd"
down_revision = "d8f2a4c1b6e9"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "supervisor_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("updated", sa.String(40), nullable=False),
        sa.Column("request", sa.JSON(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("supervisor_runs")
