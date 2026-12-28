"""add seen_in_theaters and theater to collection_items

Revision ID: d1e2f3a4b5c6
Revises: c0d1e2f3a4b5
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d1e2f3a4b5c6"
down_revision: Union[str, None] = "c0d1e2f3a4b5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "collection_items",
        sa.Column("seen_in_theaters", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column("collection_items", sa.Column("theater", sa.String(200), nullable=True))


def downgrade() -> None:
    op.drop_column("collection_items", "theater")
    op.drop_column("collection_items", "seen_in_theaters")
