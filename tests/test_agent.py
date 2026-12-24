"""
Automated test script for QanotSharq Agent.
Run: python -m tests.test_agent

Tests the agent through the FastAPI endpoint.
Requires the server to be running on localhost:8000.
"""
import requests
import json
import sys
from datetime import date

BASE_URL = "http://localhost:8000"

def test_chat(message: str, session_id: str = None) -> dict:
    """Send a chat message and return the response. Without a session_id it starts a new conversation."""
    payload = {"message": message, "session_id": session_id}
    resp = requests.post(f"{BASE_URL}/api/chat", json=payload)
    if resp.status_code != 200:
        print(f"  ERROR: Status {resp.status_code} — {resp.text}")
        return None
    return resp.json()

def flight_dates(result: dict) -> set:
    """The departure dates of all flights the agent found."""
    return {
        flight["departure_time"][:10]
        for tool_result in result["tool_results"]
        for flight in tool_result["data"].get("flights", [])
    }

def test_follow_up() -> dict:
    """Two messages in one session; the second only makes sense with the first."""
    first = test_chat("Is there a flight from Tashkent to Seoul tomorrow?")
    return first and test_chat("And from Seoul to Tashkent on the same day?", first["session_id"])

def next_january_5() -> str:
    today = date.today()
    return date(today.year + (today > date(today.year, 1, 5)), 1, 5).isoformat()

def test_new_booking() -> dict:
    """The user picks a flight to book. They can't have a PNR yet."""
    first = test_chat("Ertaga Toshkentdan Seulga reys bormi?")
    return first and test_chat("Shuni bron qilmoqchiman", first["session_id"])

def run_tests():
    passed = 0
    failed = 0
    total = 0

    tests = [
        {
            "name": "Health check",
            "action": lambda: requests.get(BASE_URL).json(),
            "check": lambda r: r.get("status") == "ok"
        },
        {
            "name": "English greeting",
            "action": lambda: test_chat("Hello!"),
            "check": lambda r: r and len(r["response"]) > 20 and len(r["tool_calls_made"]) == 0
        },
        {
            "name": "Uzbek greeting",
            "action": lambda: test_chat("Assalomu alaykum!"),
            "check": lambda r: r and len(r["response"]) > 20 and len(r["tool_calls_made"]) == 0
        },
        {
            "name": "Korean greeting",
            "action": lambda: test_chat("안녕하세요!"),
            "check": lambda r: r and len(r["response"]) > 20 and len(r["tool_calls_made"]) == 0
        },
        {
            "name": "Flight search uses tool",
            "action": lambda: test_chat("Find flights from Tashkent to Seoul tomorrow"),
            "check": lambda r: r and "search_flights" in r["tool_calls_made"]
        },
        {
            "name": "Date-range search uses a single tool call",
            "action": lambda: test_chat("Show me flights from Seoul to Tashkent between January 1 and January 10"),
            "check": lambda r: r and sum(1 for t in r["tool_results"] if t["tool"] == "search_flights") == 1
        },
        {
            # The frontend draws the flights from tool_results; the text must not repeat them.
            "name": "Flights are summarized, not written out",
            "action": lambda: test_chat("List all flights from Tashkent to Istanbul next week"),
            "check": lambda r: r and r["tool_results"] and len(r["response"].splitlines()) <= 5
                and r["response"].count("QS-") <= 1 and "flight" in r["response"].lower()
        },
        {
            "name": "Date without a year means the upcoming one",
            "action": lambda: test_chat("Is there a flight from Seoul to Tashkent on January 5?"),
            "check": lambda r: r and flight_dates(r) == {next_january_5()}
        },
        {
            "name": "Server remembers the conversation",
            "action": test_follow_up,
            "check": lambda r: r and "search_flights" in r["tool_calls_made"]
        },
        {
            "name": "Reversed date range is rejected",
            "action": lambda: requests.get(
                f"{BASE_URL}/api/flights",
                params={"origin": "ICN", "destination": "TAS", "date": "2027-01-10", "date_to": "2027-01-01"},
            ).json(),
            "check": lambda r: isinstance(r, dict) and "error" in r
        },
        {
            "name": "Flight status uses tool",
            "action": lambda: test_chat("Status of QS-101?"),
            "check": lambda r: r and "get_flight_status" in r["tool_calls_made"]
        },
        {
            "name": "Invalid PNR handled gracefully",
            "action": lambda: test_chat("Check booking XXXXXX, last name Karimov"),
            "check": lambda r: r and any(
                t["tool"] == "get_booking" and t["data"].get("message", "").startswith("Booking not found")
                for t in r["tool_results"]
            )
        },
        {
            "name": "New booking doesn't ask for a PNR",
            "action": test_new_booking,
            "check": lambda r: r and "PNR" not in r["response"] and "get_booking" not in r["tool_calls_made"]
        },
        {
            "name": "Airport listing works",
            "action": lambda: requests.get(f"{BASE_URL}/api/flights/airports").json(),
            "check": lambda r: isinstance(r, list) and len(r) == 10
        },
    ]

    for test in tests:
        total += 1
        print(f"\n{'='*60}")
        print(f"Test {total}: {test['name']}")
        print(f"{'='*60}")

        try:
            result = test["action"]()
            if test["check"](result):
                print(f"  ✅ PASSED")
                if isinstance(result, dict) and "response" in result:
                    # Print first 200 chars of response
                    print(f"  Response: {result['response'][:200]}...")
                    print(f"  Tools: {result.get('tool_calls_made', [])}")
                passed += 1
            else:
                print(f"  ❌ FAILED")
                print(f"  Result: {json.dumps(result, indent=2, ensure_ascii=False)[:500]}")
                failed += 1
        except Exception as e:
            print(f"  ❌ ERROR: {e}")
            failed += 1

    print(f"\n{'='*60}")
    print(f"Results: {passed}/{total} passed, {failed} failed")
    print(f"{'='*60}")

    return failed == 0

if __name__ == "__main__":
    # Check server is running
    try:
        requests.get(BASE_URL)
    except requests.ConnectionError:
        print("ERROR: Server is not running. Start it with: uvicorn app.main:app --reload")
        sys.exit(1)

    success = run_tests()
    sys.exit(0 if success else 1)
