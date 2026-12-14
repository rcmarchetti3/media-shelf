"""add finished_at to collection_items

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e6f7a8b9c0d1"
down_revision: Union[str, None] = "d5e6f7a8b9c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "collection_items",
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_collection_user_finished", "collection_items", ["user_id", "finished_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_collection_user_finished", table_name="collection_items")
    op.drop_column("collection_items", "finished_at")
