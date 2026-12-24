import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base


class Booking(Base):
    __tablename__ = "bookings"

    # status can be: confirmed, cancelled, checked_in, completed

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pnr_code: Mapped[str] = mapped_column(String(6), unique=True, nullable=False, index=True)
    passenger_id: Mapped[int] = mapped_column(Integer, ForeignKey("passengers.id"), nullable=False)
    flight_id: Mapped[int] = mapped_column(Integer, ForeignKey("flights.id"), nullable=False)
    fare_class: Mapped[str] = mapped_column(String(10), nullable=False)
    seat_number: Mapped[Optional[str]] = mapped_column(String(5))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="confirmed")
    baggage_kg: Mapped[int] = mapped_column(Integer, default=20)
    total_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2))
    booked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=func.now()
    )
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Sent by the booking page, so that a double click makes one booking.
    idempotency_key: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, unique=True)

    passenger = relationship("Passenger", backref="bookings")
    other_passengers = relationship("Passenger", secondary="booking_passengers", order_by="Passenger.id")
    flight = relationship("Flight", backref="bookings")


class BookingPassenger(Base):
    """Everyone in a group booking except the first passenger, who is Booking.passenger."""

    __tablename__ = "booking_passengers"

    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"), primary_key=True)
    passenger_id: Mapped[int] = mapped_column(ForeignKey("passengers.id"), primary_key=True, index=True)
