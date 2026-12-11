import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class PlayLog(Base):
    """One time a record went on the turntable. Last played and play count are
    derived from these rows."""

    __tablename__ = "play_logs"
    __table_args__ = (
        Index("ix_play_logs_user_played", "user_id", "played_at"),
        Index("ix_play_logs_item_played", "item_id", "played_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("collection_items.id", ondelete="CASCADE")
    )
    played_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
