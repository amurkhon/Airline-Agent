from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base


class Flight(Base):
    __tablename__ = "flights"

    # status can be: scheduled, boarding, departed, arrived, delayed, cancelled

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    flight_number: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    origin: Mapped[str] = mapped_column(String(3), ForeignKey("airports.code"), nullable=False)
    destination: Mapped[str] = mapped_column(String(3), ForeignKey("airports.code"), nullable=False)
    departure_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    arrival_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    aircraft: Mapped[Optional[str]] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="scheduled")
    economy_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2))
    business_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2))
    economy_seats: Mapped[int] = mapped_column(Integer, default=150)
    business_seats: Mapped[int] = mapped_column(Integer, default=30)
    gate: Mapped[Optional[str]] = mapped_column(String(5))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=func.now()
    )

    origin_airport = relationship("Airport", foreign_keys=[origin])
    destination_airport = relationship("Airport", foreign_keys=[destination])
