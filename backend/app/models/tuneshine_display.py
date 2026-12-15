import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class TuneshineDisplay(Base):
    """The record MediaShelf put on a user's Tuneshine, and when it comes off."""

    __tablename__ = "tuneshine_display"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("collection_items.id", ondelete="CASCADE")
    )
    token: Mapped[str] = mapped_column(String(64))
    clears_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
