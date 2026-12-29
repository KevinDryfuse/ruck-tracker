"""Add the photos table.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-28
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "photos",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ruck_id", sa.Integer(), sa.ForeignKey("rucks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=32), nullable=False, unique=True),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("caption", sa.String(length=200)),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_photos_ruck_id", "photos", ["ruck_id"])


def downgrade() -> None:
    op.drop_index("ix_photos_ruck_id", table_name="photos")
    op.drop_table("photos")
