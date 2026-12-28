"""Create the rucks table.

Revision ID: 0001
Revises:
Create Date: 2026-12-28
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rucks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("local_date", sa.Date(), nullable=False),
        sa.Column("distance_m", sa.Float(), nullable=False),
        sa.Column("duration_s", sa.Integer()),
        sa.Column("elevation_gain_m", sa.Float()),
        sa.Column("pack_weight_lb", sa.Float()),
        sa.Column("title", sa.String(length=200)),
        sa.Column("log_entry", sa.Text()),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.String(length=128), unique=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_rucks_local_date", "rucks", ["local_date"])


def downgrade() -> None:
    op.drop_index("ix_rucks_local_date", table_name="rucks")
    op.drop_table("rucks")
