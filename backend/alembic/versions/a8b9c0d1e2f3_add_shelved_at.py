"""add shelved_at to collection_items

Revision ID: a8b9c0d1e2f3
Revises: f7a8b9c0d1e2
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a8b9c0d1e2f3"
down_revision: Union[str, None] = "f7a8b9c0d1e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("collection_items", sa.Column("shelved_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("collection_items", "shelved_at")
