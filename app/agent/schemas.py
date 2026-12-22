"""OpenAI tool schema definitions (function-calling specs) for the agent's tools."""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_flights",
            "description": (
                "Search for available QanotSharq flights between two airports on a specific date, or "
                "on every day of a date range (pass date_to). Use this when the user wants to find "
                "flights, check availability, or compare flight options. For a period such as "
                "'early January' or 'next week', make ONE call with date and date_to; never call this "
                "once per day. The user might mention city names instead of airport codes — map them: "
                "Tashkent=TAS, Seoul/Incheon=ICN, Busan=PUS, Dubai=DXB, Istanbul=IST, Moscow=SVO, "
                "New York=JFK, Frankfurt=FRA, Samarkand=SKD, Bukhara=BHK."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "origin": {
                        "type": "string",
                        "description": "Origin airport IATA code (e.g., TAS, ICN)",
                    },
                    "destination": {
                        "type": "string",
                        "description": "Destination airport IATA code (e.g., ICN, DXB)",
                    },
                    "date": {
                        "type": "string",
                        "description": (
                            "Travel date in YYYY-MM-DD format. When date_to is given, this is the "
                            "first day of the range."
                        ),
                    },
                    "date_to": {
                        "type": "string",
                        "description": (
                            "Optional: last day of a date range in YYYY-MM-DD format, inclusive. "
                            "Returns all flights from date through date_to in a single call. "
                            "At most 31 days. Omit for a single-day search."
                        ),
                    },
                },
                "required": ["origin", "destination", "date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_flight_status",
            "description": (
                "Get the current status of a specific QanotSharq flight by flight number. Returns "
                "gate, departure/arrival times, delay info, and current status. Use when user asks "
                "about a specific flight status, delays, or gate information."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "flight_number": {
                        "type": "string",
                        "description": "QanotSharq flight number (e.g., QS-101, QS101)",
                    },
                    "date": {
                        "type": "string",
                        "description": (
                            "Optional: specific date in YYYY-MM-DD format. If not provided, returns "
                            "the nearest upcoming flight."
                        ),
                    },
                },
                "required": ["flight_number"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_booking",
            "description": (
                "Look up a booking/reservation by PNR (booking reference) code. Returns passenger "
                "info, flight details, seat, baggage allowance, and booking status. Use when user "
                "provides a PNR/booking code or asks about their reservation."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "pnr_code": {
                        "type": "string",
                        "description": "6-character booking reference / PNR code (e.g., QS4K7X)",
                    },
                },
                "required": ["pnr_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_booking",
            "description": (
                "Cancel an existing booking by PNR code. This action is irreversible. Only use when "
                "the user explicitly confirms they want to cancel. Always confirm with the user before "
                "calling this tool."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "pnr_code": {
                        "type": "string",
                        "description": "6-character booking reference / PNR code to cancel",
                    },
                },
                "required": ["pnr_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_passenger_bookings",
            "description": (
                "Find all bookings for a specific passenger using their email address or passport "
                "number. Use when the user wants to see all their reservations but doesn't have a "
                "specific PNR code."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "email": {
                        "type": "string",
                        "description": "Passenger's email address",
                    },
                    "passport_no": {
                        "type": "string",
                        "description": "Passenger's passport number",
                    },
                },
                "required": [],
            },
        },
    },
]
