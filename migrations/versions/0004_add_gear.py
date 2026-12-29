"""Add the gear table and the shoes of a ruck.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-28
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "gear",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("note", sa.String(length=500)),
        sa.Column("started_on", sa.Date()),
        sa.Column("retired_on", sa.Date()),
        sa.Column("weight_lb", sa.Float()),
        sa.Column("start_miles", sa.Float(), nullable=False, server_default="0"),
        sa.Column("life_miles", sa.Float()),
        sa.Column("worn_now", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    # A plain column, with no foreign key. The comment on Ruck.shoes_id says why.
    # Do not use batch mode on rucks: it rebuilds the table, and that deletes the photos and routes.
    op.add_column("rucks", sa.Column("shoes_id", sa.Integer()))
    op.create_index("ix_rucks_shoes_id", "rucks", ["shoes_id"])


def downgrade() -> None:
    op.drop_index("ix_rucks_shoes_id", table_name="rucks")
    op.drop_column("rucks", "shoes_id")
    op.drop_table("gear")
