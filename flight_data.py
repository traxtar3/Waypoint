"""Live flight lookup and status from FlightAware AeroAPI (v4).

FlightAware's website terms forbid automated retrieval of its pages; AeroAPI
is its sanctioned API. The key belongs to the group (an administrator enters
it in Flight data settings, or HOKU_FLIGHTAWARE_KEY); it never reaches the
browser. AeroAPI's /flights/{ident} covers about 10 days back to 2 days
ahead (with live status, gates and delays); further ahead, published airline
schedules (/schedules) cover up to a year. All AeroAPI times are UTC; they
are shown in each airport's local time.
"""

import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import itinerary
import location_reference
from hoku_env import env

SETTINGS_KEY = "flight_config"
DEFAULT_URL = "https://aeroapi.flightaware.com/aeroapi"
TIMEOUT = 15
LIVE_DAYS_AHEAD = 2
LIVE_DAYS_BACK = 10
_cache = {}
_lock = threading.Lock()


# ---- Settings -------------------------------------------------------------


def config(db):
    row = db.execute(
        "SELECT value FROM settings WHERE key=?", (SETTINGS_KEY,)
    ).fetchone()
    saved = {}
    if row:
        try:
            saved = json.loads(row[0]) or {}
        except ValueError:
            saved = {}
    return {
        "api_key": saved.get("api_key") or env("FLIGHTAWARE_KEY", ""),
        "url": (env("FLIGHTAWARE_URL", "") or DEFAULT_URL).rstrip("/"),
    }


def save(db, p):
    """Store or clear the key. An empty key keeps the saved one unless clear_api_key."""
    key = str(p.get("api_key") or "").strip()
    if not key and p.get("clear_api_key") is not True:
        return config(db)
    if len(key) > 200 or re.search(r"\s", key):
        raise ValueError("That doesn't look like an AeroAPI key")
    db.execute(
        "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (SETTINGS_KEY, json.dumps({"api_key": key})),
    )
    return config(db)


def public(cfg):
    return {"api_key_set": bool(cfg["api_key"]), "provider": "FlightAware AeroAPI"}


# ---- AeroAPI calls --------------------------------------------------------


def _get(cfg, path, params=None, cache=False):
    if not cfg["api_key"]:
        raise ValueError(
            "Flight lookup isn't set up yet. An administrator can add a FlightAware AeroAPI key under Flight data."
        )
    url = cfg["url"] + path + ("?" + urllib.parse.urlencode(params) if params else "")
    if cache and url in _cache:
        return _cache[url]
    request = urllib.request.Request(
        url, headers={"x-apikey": cfg["api_key"], "Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code in (401, 403):
            raise ValueError("FlightAware didn't accept the AeroAPI key") from exc
        if exc.code == 404:
            return {}
        if exc.code == 429:
            raise ValueError(
                "FlightAware's rate limit was reached; try again in a minute"
            ) from exc
        raise ValueError(f"FlightAware returned an error ({exc.code})") from exc
    except (OSError, ValueError) as exc:
        raise ValueError("FlightAware is unreachable right now") from exc
    if cache:
        with _lock:
            _cache[url] = data
    return data


def _airport(cfg, code):
    """Airport details for schedule results, which give only the code."""
    data = _get(cfg, f"/airports/{urllib.parse.quote(code)}", cache=True)
    return {
        "code_iata": data.get("code_iata") or code,
        "name": data.get("name") or "",
        "city": data.get("city") or "",
        "timezone": data.get("timezone") or "",
        "state": data.get("state") or "",
        "country_code": data.get("country_code") or "",
    }


def _airline(cfg, code):
    if not code:
        return ""
    data = _get(cfg, f"/operators/{urllib.parse.quote(code)}", cache=True)
    return data.get("shortname") or data.get("name") or ""


# ---- Lookup ---------------------------------------------------------------


def parse_ident(carrier, number):
    """('UA', '325') from "UA", "325" or "", "UA 325". Raises ValueError."""
    text = f"{carrier or ''} {number or ''}".upper()
    match = re.search(r"\b([A-Z0-9]{2}[A-Z]?)\s*0*(\d{1,4})\b", text)
    if not match or match[1].isdigit():
        raise ValueError(
            "Enter the airline code and flight number, like UA 325 or DL 398"
        )
    return match[1], match[2]


def _local(stamp, zone):
    """('2026-12-05', '16:59') for a UTC timestamp in an airport's zone."""
    if not stamp or not zone:
        return None, None
    moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    local = moment.astimezone(ZoneInfo(zone))
    return local.date().isoformat(), local.strftime("%H:%M")


def _place_label(airport):
    city = airport.get("city") or airport.get("name") or airport.get("code_iata")
    return city


def _normalize(cfg, raw, live):
    origin, dest = raw["origin"], raw["destination"]
    out_day, out_time = _local(raw.get("scheduled_out"), origin.get("timezone"))
    in_day, in_time = _local(raw.get("scheduled_in"), dest.get("timezone"))
    if not out_day or not in_day:
        return None
    code = raw.get("operator_iata") or raw.get("operator") or ""
    number = raw.get("flight_number") or ""
    airline = _airline(cfg, raw.get("operator_icao") or raw.get("operator") or code)
    flight = {
        "carrier": airline or code,
        "flight_number": f"{code} {number}".strip(),
        "title": f"{airline + ' ' if airline else ''}{code} {number} to {_place_label(dest)}".strip(),
        "day": out_day,
        "start": out_time,
        "end_day": in_day,
        "end": in_time,
        "departure_airport": origin.get("code_iata") or origin.get("code") or "",
        "arrival_airport": dest.get("code_iata") or dest.get("code") or "",
        "departure_city": _place_label(origin),
        "arrival_city": _place_label(dest),
        "departure_zone": origin.get("timezone") or "",
        "arrival_zone": dest.get("timezone") or "",
        "departure_name": origin.get("name") or "",
        "arrival_name": dest.get("name") or "",
        "departure_terminal": raw.get("terminal_origin") or "",
        "arrival_terminal": raw.get("terminal_destination") or "",
        "departure_gate": raw.get("gate_origin") or "",
        "arrival_gate": raw.get("gate_destination") or "",
        "aircraft_type": raw.get("aircraft_type") or "",
        "source": "live" if live else "schedule",
    }
    if live:
        est_out = _local(
            raw.get("actual_out") or raw.get("estimated_out"), origin.get("timezone")
        )
        est_in = _local(
            raw.get("actual_in") or raw.get("estimated_in"), dest.get("timezone")
        )
        flight["status"] = {
            "summary": raw.get("status") or "",
            "cancelled": bool(raw.get("cancelled")),
            "departure": {"day": est_out[0], "time": est_out[1]},
            "arrival": {"day": est_in[0], "time": est_in[1]},
            "departure_delay_min": round((raw.get("departure_delay") or 0) / 60),
            "arrival_delay_min": round((raw.get("arrival_delay") or 0) / 60),
        }
    return flight


def lookup(cfg, carrier, number, day, today=None):
    """Flights with this number departing on this local date: a list of dicts."""
    code, num = parse_ident(carrier, number)
    try:
        wanted = date.fromisoformat(str(day))
    except ValueError as exc:
        raise ValueError("Choose the departure date") from exc
    today = today or datetime.now(timezone.utc).date()
    # Local dates can be a day either side of the UTC date.
    start, end = wanted - timedelta(days=1), wanted + timedelta(days=2)
    flights = []
    if (
        today - timedelta(days=LIVE_DAYS_BACK - 1)
        <= wanted
        <= today + timedelta(days=LIVE_DAYS_AHEAD - 1)
    ):
        end = min(end, today + timedelta(days=LIVE_DAYS_AHEAD))
        start = max(start, today - timedelta(days=LIVE_DAYS_BACK))
        data = _get(
            cfg,
            f"/flights/{code}{num}",
            {
                "ident_type": "designator",
                "start": start.isoformat(),
                "end": end.isoformat(),
            },
        )
        raws = [(r, True) for r in data.get("flights") or []]
    elif wanted <= today + timedelta(days=365):
        if wanted < today - timedelta(days=LIVE_DAYS_BACK):
            raise ValueError("That date is too far in the past to look up")
        data = _get(
            cfg,
            f"/schedules/{start.isoformat()}/{end.isoformat()}",
            {"airline": code, "flight_number": num, "include_codeshares": "false"},
        )
        raws = []
        for item in data.get("scheduled") or []:
            o = item.get("origin_iata") or item.get("origin")
            d = item.get("destination_iata") or item.get("destination")
            if not o or not d:
                continue
            raws.append(
                (
                    {
                        "operator": code,
                        "operator_iata": code,
                        "flight_number": num,
                        "origin": _airport(cfg, o),
                        "destination": _airport(cfg, d),
                        "scheduled_out": item.get("scheduled_out"),
                        "scheduled_in": item.get("scheduled_in"),
                        "aircraft_type": item.get("aircraft_type"),
                    },
                    False,
                )
            )
    else:
        raise ValueError("Airline schedules only go about a year ahead")
    for raw, live in raws:
        if not raw.get("origin") or not raw.get("destination"):
            continue
        flight = _normalize(cfg, raw, live)
        if flight and flight["day"] == wanted.isoformat():
            if not any(
                f["departure_airport"] == flight["departure_airport"]
                and f["start"] == flight["start"]
                for f in flights
            ):
                flights.append(flight)
    return sorted(flights, key=lambda f: f["start"])


def status(cfg, event, today=None):
    """Live status for a saved flight, or None when it's outside the live window."""
    today = today or datetime.now(timezone.utc).date()
    wanted = date.fromisoformat(event["day"])
    if not (
        today - timedelta(days=LIVE_DAYS_BACK - 1)
        <= wanted
        <= today + timedelta(days=LIVE_DAYS_AHEAD - 1)
    ):
        return None
    matches = [
        f
        for f in lookup(
            cfg, event["carrier"], event["flight_number"], event["day"], today
        )
        if f.get("status")
        and (
            not event["departure_airport"]
            or f["departure_airport"] == event["departure_airport"]
        )
    ]
    return matches[0] if matches else {}


# ---- Adding a looked-up flight ---------------------------------------------


def place(db, tid, city, zone):
    """The trip destination for an airport's city, matched by time zone; added if new."""
    base = location_reference.normalize(city)
    for row in db.execute(
        "SELECT * FROM destinations WHERE trip_id=? ORDER BY position,id", (tid,)
    ):
        if (
            row["zone"] == zone
            and location_reference.normalize(row["name"].split(",")[0]) == base
        ):
            return row
    try:
        matches = location_reference.search("city", city)
    except ValueError:
        matches = []
    match = next(
        (
            m
            for m in matches
            if m["zone"] == zone and location_reference.normalize(m["city"]) == base
        ),
        None,
    )
    did = itinerary.add_destination(
        db, tid, {"name": match["label"] if match else city, "zone": zone}
    )
    return db.execute("SELECT * FROM destinations WHERE id=?", (did,)).fetchone()


def add(db, trip, flight, confirmation_number, types):
    """Save a looked-up flight as a Flight item. Returns the new event id."""
    tid = trip["id"]
    for key in ("day", "start", "end_day", "end", "departure_zone", "arrival_zone"):
        if not flight.get(key):
            raise ValueError("Incomplete flight details")
    number = re.sub(r"\s+", "", str(flight.get("flight_number", ""))).lower()
    if db.execute(
        "SELECT 1 FROM events WHERE trip_id=? AND deleted_at IS NULL AND kind='Flight' AND day=? AND lower(replace(flight_number,' ',''))=?",
        (tid, flight["day"], number),
    ).fetchone():
        raise ValueError("This flight is already on the agenda")
    origin = place(db, tid, flight["departure_city"], flight["departure_zone"])
    destination = place(db, tid, flight["arrival_city"], flight["arrival_zone"])
    event = itinerary.normalize_event(
        db,
        trip,
        {
            "title": flight.get("title") or f"Flight {flight.get('flight_number', '')}",
            "kind": "Flight",
            "day": flight["day"],
            "start": flight["start"],
            "end_day": flight["end_day"],
            "end": flight["end"],
            "origin_id": origin["id"],
            "destination_id": destination["id"],
            "location": flight.get("departure_name", ""),
            "status": "Confirmed" if confirmation_number else "Tentative",
            "confirmation_number": confirmation_number or "",
            **{
                k: flight.get(k, "")
                for k in (
                    "carrier",
                    "flight_number",
                    "departure_airport",
                    "arrival_airport",
                    "departure_terminal",
                    "arrival_terminal",
                    "departure_gate",
                    "arrival_gate",
                )
            },
        },
        types,
    )
    eid = itinerary.write_event(db, tid, event)
    db.execute(
        "INSERT INTO changes(trip_id,detail) VALUES(?,?)",
        (tid, f"Added flight: {event['title']}"),
    )
    db.execute(
        "UPDATE trips SET destination=? WHERE id=?",
        (itinerary.summary_destinations(db, tid), tid),
    )
    return eid
