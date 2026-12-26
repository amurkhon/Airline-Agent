from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app import clock
from app.db.database import Base


class Flight(Base):
    __tablename__ = "flights"
    __table_args__ = (UniqueConstraint("flight_number", "service_date", name="uq_flights_number_service_date"),)

    # status can be: scheduled, boarding, departed, arrived, delayed, cancelled.
    # Show current_status instead: nobody updates this one when the plane leaves.

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    flight_number: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    origin: Mapped[str] = mapped_column(String(3), ForeignKey("airports.code"), nullable=False)
    destination: Mapped[str] = mapped_column(String(3), ForeignKey("airports.code"), nullable=False)
    # The planned day of departure, local at the origin. A delay changes departure_time but not this.
    service_date: Mapped[date] = mapped_column(Date, nullable=False)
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

    @property
    def current_status(self) -> str:
        now = clock.now()
        if self.status == "cancelled" or now < self.departure_time:
            return self.status
        return "arrived" if self.arrival_time <= now else "departed"
