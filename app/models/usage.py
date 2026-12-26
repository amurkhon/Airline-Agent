import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Integer, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


class RequestUsage(Base):
    """One chat message or one new booking, to limit them. Kept for one day."""

    __tablename__ = "request_usage"

    # kind can be: chat, booking

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    ip: Mapped[str] = mapped_column(String(45), nullable=False, index=True)
    # Not a foreign key: the session of a failed turn is never stored.
    session_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, index=True)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=func.now(), index=True
    )
