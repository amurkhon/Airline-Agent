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
            "name": "prepare_booking",
            "description": (
                "Prepare a NEW booking of a flight. Books nothing: the app shows a button that opens the "
                "booking page, and only the user confirming there books. Never guess a value: leave out "
                "what the user hasn't said, and the tool tells you what to ask."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "origin": {"type": "string", "description": "Origin airport code, e.g. TAS"},
                    "destination": {"type": "string", "description": "Destination airport code, e.g. ICN"},
                    "date": {"type": "string", "description": "Departure date in YYYY-MM-DD format"},
                    "flight_number": {"type": "string", "description": "Flight number from search_flights, e.g. QS-101"},
                    "passengers": {
                        "type": "integer",
                        "description": "How many people fly, 1-9. Leave out unless the user said it.",
                    },
                    "fare_class": {
                        "type": "string",
                        "enum": ["economy", "business"],
                        "description": "Leave out unless the user chose it.",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_booking",
            "description": (
                "Look up a booking/reservation by PNR (booking reference) code and the passenger's last "
                "name. Returns passenger info, flight details, seat, baggage allowance, and booking "
                "status. Needs both values from the user."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "pnr_code": {
                        "type": "string",
                        "description": "6-character booking reference / PNR code (e.g., QS4K7X)",
                    },
                    "last_name": {
                        "type": "string",
                        "description": (
                            "Passenger's last name, letter by letter as the user typed it. Never "
                            "transliterate, translate or correct it. Leave out if the user hasn't "
                            "given a last name."
                        ),
                    },
                },
                "required": ["pnr_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_cancellation",
            "description": (
                "Prepare the cancellation of a booking by PNR code. Does not cancel it: the app shows a "
                "button that opens a page, and only the user confirming there cancels. Use as soon as "
                "the user asks to cancel."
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
                "List all bookings of the passenger whose PNR and last name were already checked with "
                "get_booking in this chat. Use when the user wants to see all their reservations."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_policies",
            "description": (
                "Search QanotSharq's policy documents: baggage, allowed and forbidden items, refunds and changes, "
                "correcting a name, check-in, documents, "
                "seats, delays (meals, hotel, compensation), children, pets, special assistance and medicine. Use for "
                "every question about a rule, limit, fee or service."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    # The name matters: as "query", the model often left it in Uzbek or Korean.
                    "english_question": {
                        "type": "string",
                        "description": (
                            "The user's question TRANSLATED INTO ENGLISH, as one full sentence, with what "
                            "earlier messages make clear. E.g. for 'Mushugim uchun narxi qancha?' write "
                            "'What is the fee for taking a cat on the plane?'"
                        ),
                    },
                },
                "required": ["english_question"],
            },
        },
    },
]

# Every tool also asks for the reply language, see _language_reminder in agent.py.
for _tool in TOOLS:
    _parameters = _tool["function"]["parameters"]
    _parameters["properties"] = {
        "reply_language": {
            "type": "string",
            "description": "Language of the user's latest message, in English, e.g. English, Uzbek, Korean, Russian.",
        },
        **_parameters["properties"],
    }
    _parameters["required"] = ["reply_language", *_parameters["required"]]
