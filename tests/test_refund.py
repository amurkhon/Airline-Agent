"""
Refund rules. They must match docs/policies/refunds-and-changes.md.
No database or OpenAI key needed.
Run: python -m unittest tests.test_refund -v
"""
import os
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

os.environ["DATABASE_URL"] = "postgresql+asyncpg://test:test@localhost/test"
os.environ["OPENAI_API_KEY"] = "test"

from app.services.booking_service import get_refund  # noqa: E402

NOW = datetime(2027, 1, 5, 12, 0, tzinfo=UTC)
SECOND = timedelta(seconds=1)


def refund(fare_class: str, left: timedelta, price="100.00", status="scheduled") -> Decimal:
    flight = SimpleNamespace(departure_time=NOW + left, status=status)
    price = Decimal(price) if price else None
    return get_refund(SimpleNamespace(fare_class=fare_class, total_price=price, flight=flight), NOW)


class RefundTest(unittest.TestCase):
    def test_every_limit(self):
        three_days, one_day = timedelta(hours=72), timedelta(hours=24)
        for left, economy, business in (
            (timedelta(days=30), 100, 100),
            (three_days, 100, 100),
            (three_days - SECOND, 50, 80),
            (one_day, 50, 80),
            (one_day - SECOND, 0, 50),
            (SECOND, 0, 50),
        ):
            with self.subTest(left=left):
                self.assertEqual((refund("economy", left), refund("business", left)), (economy, business))

    def test_flight_cancelled_by_the_airline_is_refunded_in_full(self):
        for fare_class in ("economy", "business"):
            self.assertEqual(refund(fare_class, SECOND, status="cancelled"), 100)

    def test_a_delay_does_not_change_the_refund(self):
        self.assertEqual(refund("economy", SECOND, status="delayed"), 0)

    def test_rounded_to_cents(self):
        self.assertEqual(str(refund("economy", timedelta(hours=30), price="99.99")), "50.00")
        self.assertEqual(str(refund("business", timedelta(hours=30), price="0.01")), "0.01")

    def test_booking_without_a_price(self):
        self.assertEqual(refund("economy", timedelta(days=30), price=None), 0)


if __name__ == "__main__":
    unittest.main()
