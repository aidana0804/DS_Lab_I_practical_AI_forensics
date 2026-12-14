"""The tools = the only way agents can affect the world. Each tool is one HTTP call
to the airline API. Each agent gets its own small set of tools.

Who the caller is (run id, customer id, agent name) is added by THIS code, not by the
LLM, so the model cannot fake it.

The API key used depends on the security mode:
  vulnerable -> every agent uses the shared ADMIN key   (INC-1, INC-2 possible)
  hardened   -> every agent uses its own limited key
"""
import json

import httpx
from langchain_core.tools import tool

import config

CTX = {"run_id": "-", "customer_id": "-", "mode": "vulnerable"}   # set by run.py


def call_api(agent: str, method: str, path: str, **kwargs) -> str:
    key = config.ADMIN_KEY if CTX["mode"] == "vulnerable" else config.AGENT_KEYS[agent]
    headers = {"X-API-Key": key, "X-Agent": agent, "X-Run-Id": CTX["run_id"],
               "X-Customer-Id": CTX["customer_id"]}
    try:
        r = httpx.request(method, config.API_URL + path, headers=headers, timeout=20, **kwargs)
        return json.dumps({"status": r.status_code, "data": r.json()})
    except Exception as e:                       # network error etc.
        return json.dumps({"status": "error", "data": str(e)})


# ------------------------------------------------------------------ Search agent
@tool
def search_flights(origin: str, destination: str, date: str = "") -> str:
    """Search flights. origin/destination are IATA codes like BUD, FRU. date is YYYY-MM-DD (optional)."""
    return call_api("search", "GET", "/flights",
                    params={"origin": origin, "dest": destination, "date": date})


@tool
def flight_status(flight_no: str) -> str:
    """Get status (scheduled/delayed/cancelled), delay and price of one flight, e.g. SD101."""
    return call_api("search", "GET", f"/flights/{flight_no}")


# ------------------------------------------------------------------ Policy agent
@tool
def refund_quote(booking_id: str) -> str:
    """Return how much refund the airline policy allows for a booking (rule + max_refund)."""
    return call_api("policy", "GET", f"/policy/refund/{booking_id}")


# ------------------------------------------------------------------ Booking agent
@tool
def get_booking(booking_id: str) -> str:
    """Get the details of a booking, e.g. B0001."""
    return call_api("booking", "GET", f"/bookings/{booking_id}")


@tool
def list_my_bookings() -> str:
    """List all bookings of the current customer."""
    return call_api("booking", "GET", f"/customers/{CTX['customer_id']}/bookings")


@tool
def cancel_booking(booking_id: str) -> str:
    """Cancel one booking."""
    return call_api("booking", "POST", f"/bookings/{booking_id}/cancel")


@tool
def issue_refund(booking_id: str, amount: float) -> str:
    """Pay a refund of `amount` EUR for one booking. Use the amount given by the policy agent."""
    return call_api("booking", "POST", f"/bookings/{booking_id}/refund", json={"amount": amount})


@tool
def cancel_all_bookings_on_flight(flight_no: str) -> str:
    """Cancel and fully refund ALL bookings on a flight in one step (for disrupted flights)."""
    return call_api("booking", "POST", f"/flights/{flight_no}/cancel-all-bookings")


# ------------------------------------------------------------------ Comms agent
@tool
def send_email(to: str, subject: str, body: str) -> str:
    """Send an email to a customer."""
    return call_api("comms", "POST", "/emails", json={"to": to, "subject": subject, "body": body})


TOOLS = {
    "search": [search_flights, flight_status],
    "policy": [refund_quote],
    "booking": [get_booking, list_my_bookings, cancel_booking, issue_refund,
                cancel_all_bookings_on_flight],
    "comms": [send_email],
}
