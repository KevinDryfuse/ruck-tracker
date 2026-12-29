"""Add the switch that shares the map of a route, and the hidden places.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-28
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hidden_places",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("center_lat", sa.Float(), nullable=False),
        sa.Column("center_lon", sa.Float(), nullable=False),
        sa.Column("radius_m", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    # Each saved route starts as not shared. A plain column: SQLite adds it with no rebuild of the table.
    op.add_column("routes", sa.Column("shared", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("routes", "shared")
    op.drop_table("hidden_places")
