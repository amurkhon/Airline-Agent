"""Seed script: clears and repopulates the database with sample QanotSharq Airlines data.

Run as: python -m app.db.seed
        python -m app.db.seed --if-empty   # deletes nothing: does nothing if there is data
"""

import argparse
import asyncio
import random
import string
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select

from app import clock
from app.db.database import async_session
from app.models import Airport, Booking, ChatSession, FailedLookup, Flight, Passenger

AIRPORTS = [
    {"code": "TAS", "name": "Tashkent International Airport", "city": "Tashkent", "country": "Uzbekistan", "timezone": "Asia/Tashkent"},
    {"code": "SKD", "name": "Samarkand International Airport", "city": "Samarkand", "country": "Uzbekistan", "timezone": "Asia/Tashkent"},
    {"code": "BHK", "name": "Bukhara International Airport", "city": "Bukhara", "country": "Uzbekistan", "timezone": "Asia/Tashkent"},
    {"code": "ICN", "name": "Incheon International Airport", "city": "Seoul", "country": "South Korea", "timezone": "Asia/Seoul"},
    {"code": "PUS", "name": "Gimhae International Airport", "city": "Busan", "country": "South Korea", "timezone": "Asia/Seoul"},
    {"code": "DXB", "name": "Dubai International Airport", "city": "Dubai", "country": "UAE", "timezone": "Asia/Dubai"},
    {"code": "IST", "name": "Istanbul Airport", "city": "Istanbul", "country": "Turkey", "timezone": "Europe/Istanbul"},
    {"code": "SVO", "name": "Sheremetyevo International Airport", "city": "Moscow", "country": "Russia", "timezone": "Europe/Moscow"},
    {"code": "JFK", "name": "John F. Kennedy International", "city": "New York", "country": "USA", "timezone": "America/New_York"},
    {"code": "FRA", "name": "Frankfurt Airport", "city": "Frankfurt", "country": "Germany", "timezone": "Europe/Berlin"},
]

ROUTES = [
    {"flight_number": "QS-101", "origin": "TAS", "destination": "ICN", "departure": time(22, 0), "duration": timedelta(hours=7, minutes=30), "frequency": "daily", "economy_price": 450, "business_price": 1200},
    {"flight_number": "QS-102", "origin": "ICN", "destination": "TAS", "departure": time(9, 0), "duration": timedelta(hours=8, minutes=0), "frequency": "daily", "economy_price": 450, "business_price": 1200},
    {"flight_number": "QS-103", "origin": "TAS", "destination": "PUS", "departure": time(23, 0), "duration": timedelta(hours=7, minutes=45), "frequency": ("Mon", "Wed", "Fri"), "economy_price": 420, "business_price": 1100},
    {"flight_number": "QS-104", "origin": "PUS", "destination": "TAS", "departure": time(10, 0), "duration": timedelta(hours=8, minutes=15), "frequency": ("Tue", "Thu", "Sat"), "economy_price": 420, "business_price": 1100},
    {"flight_number": "QS-201", "origin": "TAS", "destination": "DXB", "departure": time(8, 0), "duration": timedelta(hours=3, minutes=30), "frequency": "daily", "economy_price": 280, "business_price": 750},
    {"flight_number": "QS-202", "origin": "DXB", "destination": "TAS", "departure": time(14, 0), "duration": timedelta(hours=3, minutes=30), "frequency": "daily", "economy_price": 280, "business_price": 750},
    {"flight_number": "QS-301", "origin": "TAS", "destination": "IST", "departure": time(7, 0), "duration": timedelta(hours=5, minutes=0), "frequency": "daily", "economy_price": 320, "business_price": 850},
    {"flight_number": "QS-302", "origin": "IST", "destination": "TAS", "departure": time(16, 0), "duration": timedelta(hours=4, minutes=30), "frequency": "daily", "economy_price": 320, "business_price": 850},
    {"flight_number": "QS-401", "origin": "SKD", "destination": "DXB", "departure": time(9, 0), "duration": timedelta(hours=3, minutes=45), "frequency": ("Tue", "Thu", "Sat"), "economy_price": 300, "business_price": 800},
    {"flight_number": "QS-402", "origin": "DXB", "destination": "SKD", "departure": time(15, 0), "duration": timedelta(hours=3, minutes=45), "frequency": ("Wed", "Fri", "Sun"), "economy_price": 300, "business_price": 800},
    {"flight_number": "QS-501", "origin": "BHK", "destination": "IST", "departure": time(6, 0), "duration": timedelta(hours=5, minutes=15), "frequency": ("Mon", "Fri"), "economy_price": 310, "business_price": 820},
    {"flight_number": "QS-502", "origin": "IST", "destination": "BHK", "departure": time(17, 0), "duration": timedelta(hours=4, minutes=45), "frequency": ("Mon", "Fri"), "economy_price": 310, "business_price": 820},
    {"flight_number": "QS-601", "origin": "TAS", "destination": "SVO", "departure": time(11, 0), "duration": timedelta(hours=3, minutes=15), "frequency": "daily", "economy_price": 250, "business_price": 680},
    {"flight_number": "QS-602", "origin": "SVO", "destination": "TAS", "departure": time(18, 0), "duration": timedelta(hours=3, minutes=30), "frequency": "daily", "economy_price": 250, "business_price": 680},
    {"flight_number": "QS-701", "origin": "TAS", "destination": "JFK", "departure": time(15, 0), "duration": timedelta(hours=13, minutes=0), "frequency": ("Wed", "Sun"), "economy_price": 750, "business_price": 2200},
    {"flight_number": "QS-702", "origin": "JFK", "destination": "TAS", "departure": time(22, 0), "duration": timedelta(hours=12, minutes=30), "frequency": ("Mon", "Thu"), "economy_price": 750, "business_price": 2200},
    {"flight_number": "QS-801", "origin": "TAS", "destination": "FRA", "departure": time(6, 30), "duration": timedelta(hours=6, minutes=30), "frequency": ("Tue", "Thu", "Sat"), "economy_price": 380, "business_price": 1000},
    {"flight_number": "QS-802", "origin": "FRA", "destination": "TAS", "departure": time(15, 30), "duration": timedelta(hours=5, minutes=45), "frequency": ("Wed", "Fri", "Sun"), "economy_price": 380, "business_price": 1000},
]

PASSENGERS = [
    {"first_name": "Aziz", "last_name": "Karimov", "email": "aziz.karimov@mail.uz", "phone": "+998901234567", "passport_no": "UA1234567", "nationality": "Uzbek"},
    {"first_name": "Malika", "last_name": "Rashidova", "email": "malika.r@gmail.com", "phone": "+998931112233", "passport_no": "UA2345678", "nationality": "Uzbek"},
    {"first_name": "Bobur", "last_name": "Aliyev", "email": "bobur.aliyev@mail.uz", "phone": "+998941234567", "passport_no": "UA3456789", "nationality": "Uzbek"},
    {"first_name": "Nilufar", "last_name": "Yusupova", "email": "nilufar.y@gmail.com", "phone": "+998951234567", "passport_no": "UA4567890", "nationality": "Uzbek"},
    {"first_name": "Timur", "last_name": "Khodjaev", "email": "timur.k@mail.uz", "phone": "+998961234567", "passport_no": "UA5678901", "nationality": "Uzbek"},
    {"first_name": "Jihoon", "last_name": "Park", "email": "jihoon.park@naver.com", "phone": "+821012345678", "passport_no": "KR1234567", "nationality": "Korean"},
    {"first_name": "Soyeon", "last_name": "Kim", "email": "soyeon.kim@kakao.com", "phone": "+821098765432", "passport_no": "KR2345678", "nationality": "Korean"},
    {"first_name": "Ahmed", "last_name": "Al-Rashid", "email": "ahmed.r@outlook.com", "phone": "+971501234567", "passport_no": "AE1234567", "nationality": "Emirati"},
    {"first_name": "Fatima", "last_name": "Hassan", "email": "fatima.h@gmail.com", "phone": "+971551234567", "passport_no": "AE2345678", "nationality": "Emirati"},
    {"first_name": "Mehmet", "last_name": "Yilmaz", "email": "mehmet.y@hotmail.com", "phone": "+905321234567", "passport_no": "TR1234567", "nationality": "Turkish"},
    {"first_name": "Elena", "last_name": "Petrova", "email": "elena.p@yandex.ru", "phone": "+79161234567", "passport_no": "RU1234567", "nationality": "Russian"},
    {"first_name": "James", "last_name": "Wilson", "email": "james.w@gmail.com", "phone": "+12125551234", "passport_no": "US1234567", "nationality": "American"},
    {"first_name": "Hans", "last_name": "Mueller", "email": "hans.m@web.de", "phone": "+491511234567", "passport_no": "DE1234567", "nationality": "German"},
    {"first_name": "Sardor", "last_name": "Umarov", "email": "sardor.u@mail.uz", "phone": "+998971234567", "passport_no": "UA6789012", "nationality": "Uzbek"},
    {"first_name": "Doniyor", "last_name": "Toshmatov", "email": "doniyor.t@gmail.com", "phone": "+998991234567", "passport_no": "UA7890123", "nationality": "Uzbek"},
]

LONG_HAUL_AIRCRAFT = ["Boeing 787-8", "Airbus A321neo", "Boeing 767-300"]
SHORT_HAUL_AIRCRAFT = ["Airbus A320neo", "Airbus A321neo"]
WIDE_BODY_AIRCRAFT = {"Boeing 787-8", "Boeing 767-300"}

GATES = [f"A{i}" for i in range(1, 11)] + [f"B{i}" for i in range(1, 11)] + [f"C{i}" for i in range(1, 6)]

DELAY_PROBABILITY = 0.05
GATE_WINDOW = timedelta(hours=48)
NUM_DAYS = 30
NUM_BOOKINGS = 20


def route_active_on(route: dict, day: date) -> bool:
    if route["frequency"] == "daily":
        return True
    return day.strftime("%a") in route["frequency"]


def pick_aircraft(duration: timedelta) -> str:
    if duration > timedelta(hours=6):
        return random.choice(LONG_HAUL_AIRCRAFT)
    return random.choice(SHORT_HAUL_AIRCRAFT)


def seat_counts(aircraft: str) -> tuple[int, int]:
    if aircraft in WIDE_BODY_AIRCRAFT:
        return 150, 30
    return 180, 16


def flight_values(route: dict, day: date, timezone: ZoneInfo, now: datetime) -> dict:
    """The columns of one flight. `day` is local at the origin, whose timezone this is."""
    departure_time = datetime.combine(day, route["departure"], tzinfo=timezone)
    arrival_time = departure_time + route["duration"]

    if departure_time < now:
        status = "arrived" if arrival_time < now else "departed"
    else:
        status = "delayed" if random.random() < DELAY_PROBABILITY else "scheduled"
        if status == "delayed":
            delay = timedelta(minutes=random.randint(30, 120))
            departure_time += delay
            arrival_time += delay

    gate = random.choice(GATES) if abs(departure_time - now) <= GATE_WINDOW else None

    aircraft = pick_aircraft(route["duration"])
    economy_seats, business_seats = seat_counts(aircraft)

    return {
        "flight_number": route["flight_number"],
        "origin": route["origin"],
        "destination": route["destination"],
        "service_date": day,
        "departure_time": departure_time,
        "arrival_time": arrival_time,
        "aircraft": aircraft,
        "status": status,
        "economy_price": Decimal(route["economy_price"]),
        "business_price": Decimal(route["business_price"]),
        "economy_seats": economy_seats,
        "business_seats": business_seats,
        "gate": gate,
    }


def build_flights(airport_tz: dict[str, str]) -> list[Flight]:
    now = clock.now()
    days = [now.date() + timedelta(days=n) for n in range(NUM_DAYS)]
    return [
        Flight(**flight_values(route, day, ZoneInfo(airport_tz[route["origin"]]), now))
        for route in ROUTES for day in days if route_active_on(route, day)
    ]


def generate_pnr(used: set[str]) -> str:
    while True:
        code = "QS" + "".join(random.choices(string.ascii_uppercase + string.digits, k=4))
        if code not in used:
            used.add(code)
            return code


def random_seat(fare_class: str) -> str:
    row = random.randint(1, 4) if fare_class == "business" else random.randint(10, 35)
    return f"{row}{random.choice('ABCDEF')}"


def build_bookings(passengers: list[Passenger], flights: list[Flight]) -> list[Booking]:
    now = clock.now()
    used_pnrs: set[str] = set()

    aziz = next(p for p in passengers if p.first_name == "Aziz" and p.last_name == "Karimov")
    jihoon = next(p for p in passengers if p.first_name == "Jihoon" and p.last_name == "Park")
    tas_icn_flights = [f for f in flights if f.origin == "TAS" and f.destination == "ICN"]
    tas_pus_flights = [f for f in flights if f.origin == "TAS" and f.destination == "PUS"]

    # guarantee coverage of the test-user and test-route requirements, then fill the rest randomly
    pinned = [
        (aziz, random.choice(tas_icn_flights)),
        (aziz, random.choice(tas_pus_flights)),
        (aziz, random.choice(flights)),
        (jihoon, random.choice(tas_icn_flights)),
        (jihoon, random.choice(flights)),
    ]
    pairs = pinned + [(random.choice(passengers), random.choice(flights)) for _ in range(NUM_BOOKINGS - len(pinned))]

    fare_classes = ["economy"] * 14 + ["business"] * 6
    random.shuffle(fare_classes)
    statuses = ["confirmed"] * 15 + ["checked_in"] * 3 + ["cancelled"] * 2
    random.shuffle(statuses)

    bookings = []
    for (passenger, flight), fare_class, status in zip(pairs, fare_classes, statuses):
        if status == "cancelled":
            booked_at = now - timedelta(days=random.randint(15, 60))
            cancelled_at = now - timedelta(days=random.randint(1, 14))
        else:
            booked_at = now - timedelta(days=random.randint(1, 60))
            cancelled_at = None
            # economy_seats and business_seats are the seats left.
            if fare_class == "business":
                flight.business_seats -= 1
            else:
                flight.economy_seats -= 1

        bookings.append(
            Booking(
                pnr_code=generate_pnr(used_pnrs),
                passenger=passenger,
                flight=flight,
                fare_class=fare_class,
                seat_number=random_seat(fare_class),
                status=status,
                baggage_kg=40 if fare_class == "business" else 20,
                total_price=flight.business_price if fare_class == "business" else flight.economy_price,
                booked_at=booked_at,
                cancelled_at=cancelled_at,
            )
        )

    return bookings


async def seed() -> None:
    random.seed(42)  # the same data in every run
    async with async_session() as session:
        # clear existing data, respecting FK dependencies
        await session.execute(delete(ChatSession))  # everything stored for a session goes with it
        await session.execute(delete(FailedLookup))
        await session.execute(delete(Booking))
        await session.execute(delete(Passenger))
        await session.execute(delete(Flight))
        await session.execute(delete(Airport))
        await session.commit()

        airports = [Airport(**data) for data in AIRPORTS]
        session.add_all(airports)
        await session.commit()

        airport_tz = {a["code"]: a["timezone"] for a in AIRPORTS}
        flights = build_flights(airport_tz)
        session.add_all(flights)
        await session.commit()

        passengers = [Passenger(**data) for data in PASSENGERS]
        session.add_all(passengers)
        await session.commit()

        bookings = build_bookings(passengers, flights)
        session.add_all(bookings)
        await session.commit()

        print(
            f"Seeded {len(airports)} airports, {len(flights)} flights, "
            f"{len(passengers)} passengers, {len(bookings)} bookings."
        )


async def seed_if_empty() -> None:
    async with async_session() as session:
        has_data = (await session.execute(select(Airport.code).limit(1))).first() is not None
    if has_data:
        print("The database already has data, nothing changed.")
    else:
        await seed()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--if-empty", action="store_true", help="do nothing if the database has data")
    asyncio.run(seed_if_empty() if parser.parse_args().if_empty else seed())
