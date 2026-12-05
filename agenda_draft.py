"""AI-drafted agenda items from any document or pasted text.

A model reads the document and proposes agenda items and hotel stays. The draft is
stored with the document, checked against the trip (dates, cities, time zones,
duplicates) and shown for review; only the items the person selects are saved,
through the same validation as items entered by hand.
"""

import json
import re
from datetime import datetime, timedelta

import ai
import intake
import itinerary
import location_reference

CHUNK = 8_000  # Characters of document text per model request.
MAX_CHUNKS = 6
MAX_ITEMS = 120
FIELDS = {
    "kind": 40,
    "title": 200,
    "start_date": 20,
    "start_time": 20,
    "end_date": 20,
    "end_time": 20,
    "city": 160,
    "arrival_city": 160,
    "location": 300,
    "confirmation_number": 120,
    "carrier": 120,
    "flight_number": 80,
    "departure_airport": 120,
    "arrival_airport": 120,
    "departure_terminal": 80,
    "arrival_terminal": 80,
    "departure_gate": 80,
    "arrival_gate": 80,
    "notes": 600,
}
KIND_ALIASES = {
    "hotel": "Lodging",
    "accommodation": "Lodging",
    "stay": "Lodging",
    "activity": "Event",
    "dinner": "Meal",
    "lunch": "Meal",
    "breakfast": "Meal",
    "train": "Transportation",
    "bus": "Transportation",
    "ferry": "Transportation",
    "transfer": "Transportation",
    "car": "Car rental",
}
DEFAULT_CHECKIN, DEFAULT_CHECKOUT = "15:00", "11:00"

PROMPT = """You turn travel documents into itinerary items for a trip planner used by a group of friends.

Cities already on the trip: {places}.

Read the document and reply with JSON only, in this shape:
{{"items": [{{"kind": "...", "title": "...", "start_date": "YYYY-MM-DD", "start_time": "HH:MM", "end_date": "YYYY-MM-DD", "end_time": "HH:MM", "city": "...", "arrival_city": "...", "location": "...", "confirmation_number": "...", "carrier": "...", "flight_number": "...", "departure_airport": "...", "arrival_airport": "...", "departure_terminal": "...", "arrival_terminal": "...", "departure_gate": "...", "arrival_gate": "...", "notes": "..."}}],
 "skipped": ["..."]}}

Rules:
- kind is one of: {kinds}.
- List every flight, stay, reservation and activity that has a date, even if it seems unrelated; the person reviewing decides what to keep. Only things with no date at all (or plans that are just ideas) go in "skipped", as short phrases.
- Times are 24-hour local times exactly as the document gives them; don't convert time zones. Use null for anything not stated. Never invent details.
- If a date has no year, use the year that puts it nearest {start}.
- Flights: one item per flight leg, titled like "China Airlines CI 1 to Taipei". start = departure, end = arrival. city = departure city, arrival_city = arrival city, airports as IATA codes, carrier = airline name, flight_number like "UA 123".
- Hotels and other lodging: one item per stay, kind "Lodging", title = property name, start = check-in, end = check-out.
- Car rentals: separate "Car rental" items for pick-up and drop-off.
- city is the city where the item happens, with state or region and country when you can tell, such as "Naha, Okinawa, Japan" or "Melbourne, Florida, United States".
- location is the venue, address or meeting point. notes holds short useful extras (seat, room type, what to bring), not repeated details.
"""


def migrate(db):
    db.execute("""CREATE TABLE IF NOT EXISTS agenda_drafts(
        document_id INTEGER PRIMARY KEY REFERENCES documents(id),
        trip_id INTEGER NOT NULL REFERENCES trips(id),
        items TEXT NOT NULL, skipped TEXT NOT NULL DEFAULT '[]',
        model TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
        created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    # The sample-only importer this module replaces kept its own bookkeeping table.
    db.execute("DROP TABLE IF EXISTS fixture_agenda_imports")


def _chunks(text):
    pieces, current = [], ""
    for line in text.splitlines(keepends=True):
        if len(current) + len(line) > CHUNK and current:
            pieces.append(current)
            current = ""
        current += line[: CHUNK * 2]
    if current.strip():
        pieces.append(current)
    return pieces


def _clean_item(value):
    if not isinstance(value, dict):
        return None
    item = {}
    for key, limit in FIELDS.items():
        v = value.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            v = str(v)
        if not isinstance(v, str) or v.strip().lower() in {"", "null", "none", "n/a"}:
            continue
        item[key] = " ".join(v.split())[:limit]
    return item if item.get("title") else None


def _key(item):
    return (
        (item.get("kind") or "").lower(),
        item.get("start_date"),
        item.get("start_time"),
        re.sub(r"\W+", "", (item.get("flight_number") or item["title"]).lower()),
    )


def create(db, trip, did, cfg, types):
    """Ask the model for a draft of the document's agenda items and store it."""
    doc = intake.get_doc(db, trip["id"], did)
    text = doc["source_text"] or ""
    if not text.strip():
        raise ValueError(
            "No readable text in this document. Reading images and scanned PDFs isn't available yet."
        )
    places = [
        r["name"]
        for r in db.execute(
            "SELECT name FROM destinations WHERE trip_id=? ORDER BY position,id",
            (trip["id"],),
        )
    ]
    system = PROMPT.format(
        title=trip["title"],
        start=trip["start_date"],
        end=trip["end_date"],
        places="; ".join(places) or "none yet",
        kinds=", ".join(sorted(types)),
    )
    pieces = _chunks(text)
    note = ""
    if len(pieces) > MAX_CHUNKS:
        read = sum(len(p) for p in pieces[:MAX_CHUNKS])
        note = f"Only the first {read:,} characters of {len(text):,} were read."
        pieces = pieces[:MAX_CHUNKS]
    items, skipped, seen, model = [], [], set(), ""
    for n, piece in enumerate(pieces, 1):
        label = f" (part {n} of {len(pieces)})" if len(pieces) > 1 else ""
        reply, model = ai.chat(
            cfg,
            "agenda",
            [
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": f"Document{label}: {doc['filename']}\n\n{piece}",
                },
            ],
            max_tokens=3000,
        )
        try:
            data = ai.parse_json(reply)
        except ValueError:
            raise ValueError(f"{model} did not return a readable draft") from None
        if not isinstance(data, dict):
            raise ValueError(f"{model} did not return a readable draft")
        for raw in data.get("items") or []:
            item = _clean_item(raw)
            if item and _key(item) not in seen and len(items) < MAX_ITEMS:
                seen.add(_key(item))
                items.append(item)
        for s in data.get("skipped") or []:
            if isinstance(s, str) and s.strip() and len(skipped) < 50:
                skipped.append(" ".join(s.split())[:300])
    db.execute(
        "INSERT INTO agenda_drafts(document_id,trip_id,items,skipped,model,note) VALUES(?,?,?,?,?,?) "
        "ON CONFLICT(document_id) DO UPDATE SET items=excluded.items,skipped=excluded.skipped,"
        "model=excluded.model,note=excluded.note,created=CURRENT_TIMESTAMP",
        (did, trip["id"], json.dumps(items), json.dumps(skipped), model, note),
    )


def stored(db, tid, did):
    return db.execute(
        "SELECT * FROM agenda_drafts WHERE document_id=? AND trip_id=?", (did, tid)
    ).fetchone()


def _clock(value):
    if not value:
        return None
    v = value.strip().upper().replace(".", "")
    for fmt in ("%H:%M", "%I:%M %p", "%I:%M%p", "%I %p", "%I%p", "%H%M", "%H:%M:%S"):
        try:
            return datetime.strptime(v, fmt).strftime("%H:%M")
        except ValueError:
            pass
    return None


def _date(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.strip()[:10]).date().isoformat()
    except ValueError:
        return None


def _kind(value, types):
    if not value:
        return "Other" if "Other" in types else None
    for t in types:
        if t.lower() == value.lower():
            return t
    alias = KIND_ALIASES.get(value.lower())
    return alias if alias in types else ("Other" if "Other" in types else None)


US_STATES = dict(
    al="alabama",
    ak="alaska",
    az="arizona",
    ar="arkansas",
    ca="california",
    co="colorado",
    ct="connecticut",
    de="delaware",
    dc="district of columbia",
    fl="florida",
    ga="georgia",
    hi="hawaii",
    id="idaho",
    il="illinois",
    in_="indiana",
    ia="iowa",
    ks="kansas",
    ky="kentucky",
    la="louisiana",
    me="maine",
    md="maryland",
    ma="massachusetts",
    mi="michigan",
    mn="minnesota",
    ms="mississippi",
    mo="missouri",
    mt="montana",
    ne="nebraska",
    nv="nevada",
    nh="new hampshire",
    nj="new jersey",
    nm="new mexico",
    ny="new york",
    nc="north carolina",
    nd="north dakota",
    oh="ohio",
    ok="oklahoma",
    or_="oregon",
    pa="pennsylvania",
    ri="rhode island",
    sc="south carolina",
    sd="south dakota",
    tn="tennessee",
    tx="texas",
    ut="utah",
    vt="vermont",
    va="virginia",
    wa="washington",
    wv="west virginia",
    wi="wisconsin",
    wy="wyoming",
    pr="puerto rico",
    gu="guam",
    us="united states",
    usa="united states",
    uk="united kingdom",
)
US_STATES = {k.rstrip("_"): v for k, v in US_STATES.items()}


def _split(name):
    """('naha', ['okinawa', 'japan']): the city and its qualifiers, normalized."""
    parts = [location_reference.normalize(x) for x in name.split(",")]
    parts = [x for x in parts if x]
    if not parts:
        return "", []
    quals = [US_STATES.get(q, q) for q in parts[1:]]
    return parts[0], quals


def _fits(quals, label):
    """How many qualifiers appear as whole words in a place label."""
    words = f" {location_reference.normalize(label)} "
    return sum(1 for q in quals if f" {q} " in words)


def _place(db, tid, city):
    """Find a trip destination for a city name, or add one from the city catalog.

    Returns (destination row or None, label of a destination that was added or None).
    A qualified name ("Melbourne, Florida") must agree with the place it matches.
    """
    name, quals = _split(city or "")
    if not name:
        return None, None
    rows = db.execute(
        "SELECT * FROM destinations WHERE trip_id=? ORDER BY position,id", (tid,)
    ).fetchall()
    for r in rows:
        if _split(r["name"])[0] == name and (not quals or _fits(quals, r["name"])):
            return r, None
    try:
        matches = location_reference.search("city", name)
    except ValueError:
        matches = []
    matches = [m for m in matches if location_reference.normalize(m["city"]) == name]
    if quals:
        scored = [(_fits(quals, m["label"]), -i, m) for i, m in enumerate(matches)]
        scored = [x for x in scored if x[0]]
        match = max(scored, key=lambda x: x[:2])[2] if scored else None
    else:
        match = matches[0] if matches else None  # The most populous namesake.
    if not match:
        return None, None
    did = itinerary.add_destination(
        db, tid, {"name": match["label"], "zone": match["zone"]}
    )
    row = db.execute("SELECT * FROM destinations WHERE id=?", (did,)).fetchone()
    return row, match["label"]


def _existing(db, tid, kind, item, day, start):
    if kind == "Lodging":
        return db.execute(
            "SELECT 1 FROM hotel_stays WHERE trip_id=? AND deleted_at IS NULL AND checkin_day=? AND lower(title)=lower(?)",
            (tid, day, item["title"]),
        ).fetchone()
    if kind == "Flight" and item.get("flight_number"):
        number = re.sub(r"\s+", "", item["flight_number"]).lower()
        return db.execute(
            "SELECT 1 FROM events WHERE trip_id=? AND deleted_at IS NULL AND kind='Flight' AND day=? AND lower(replace(flight_number,' ',''))=?",
            (tid, day, number),
        ).fetchone()
    return db.execute(
        "SELECT 1 FROM events WHERE trip_id=? AND deleted_at IS NULL AND day=? AND start=? AND lower(title)=lower(?)",
        (tid, day, start, item["title"]),
    ).fetchone()


def _build(db, trip, item, types, doc_name):
    """Turn a draft item into a saved event or stay. Call inside a savepoint.

    Returns a row description: {kind, title, day, start, end_day, end, city, ...,
    problems, warnings, added_places, existing}.
    """
    tid = trip["id"]
    kind = _kind(item.get("kind"), types)
    day, end_day = _date(item.get("start_date")), _date(item.get("end_date"))
    start, end = _clock(item.get("start_time")), _clock(item.get("end_time"))
    problems, warnings, added = [], [], []
    row = dict(
        kind=kind or item.get("kind") or "",
        title=item["title"],
        day=day,
        start=start,
        end_day=end_day,
        end=end,
        city=item.get("city", ""),
        arrival_city=item.get("arrival_city", ""),
        location=item.get("location", ""),
        confirmation_number=item.get("confirmation_number", ""),
        carrier=item.get("carrier", ""),
        flight_number=item.get("flight_number", ""),
        departure_airport=item.get("departure_airport", ""),
        arrival_airport=item.get("arrival_airport", ""),
        notes=item.get("notes", ""),
        problems=problems,
        warnings=warnings,
        added_places=added,
        existing=False,
        outside_trip=False,
    )
    if not kind:
        problems.append("Unknown item type")
        return row
    if not day:
        problems.append("No date given")
        return row
    if kind == "Lodging":
        if not end_day:
            problems.append("No check-out date given")
            return row
        if not start:
            start = row["start"] = DEFAULT_CHECKIN
            warnings.append(f"Check-in time not given; using {DEFAULT_CHECKIN}")
        if not end:
            end = row["end"] = DEFAULT_CHECKOUT
            warnings.append(f"Check-out time not given; using {DEFAULT_CHECKOUT}")
    else:
        if not start:
            problems.append("No start time given")
            return row
        if not end:
            if kind == "Flight":
                problems.append("No arrival time given")
                return row
            end_dt = datetime.fromisoformat(f"{day}T{start}") + timedelta(hours=1)
            end, end_day = end_dt.strftime("%H:%M"), end_dt.date().isoformat()
            row.update(end=end, end_day=end_day)
            warnings.append("End time not given; assuming one hour")
    end_day = row["end_day"] = end_day or day
    if not (
        trip["start_date"] <= day <= trip["end_date"]
        and trip["start_date"] <= end_day <= trip["end_date"]
    ):
        problems.append(
            f"Outside the trip dates ({trip['start_date']} to {trip['end_date']})"
        )
        row["outside_trip"] = True
        return row
    if _existing(db, tid, kind, item, day, start):
        row["existing"] = True
        return row
    origin, label = _place(db, tid, item.get("city"))
    if label:
        added.append(label)
    destination = origin
    if kind == "Flight":
        destination, label = _place(db, tid, item.get("arrival_city"))
        if label:
            added.append(label)
    has_places = db.execute(
        "SELECT 1 FROM destinations WHERE trip_id=? LIMIT 1", (tid,)
    ).fetchone()
    if not origin and not destination and not has_places and kind != "Lodging":
        pass  # A trip without destinations can hold items without time zones.
    elif not origin or not destination:
        missing = item.get("city") if not origin else item.get("arrival_city")
        if (
            not missing
            and kind != "Flight"
            and len(
                db.execute(
                    "SELECT id FROM destinations WHERE trip_id=?", (tid,)
                ).fetchall()
            )
            == 1
        ):
            origin = destination = db.execute(
                "SELECT * FROM destinations WHERE trip_id=?", (tid,)
            ).fetchone()
        else:
            problems.append(
                f"Couldn't find the city “{missing}”" if missing else "No city given"
            )
            return row
    try:
        if kind == "Lodging":
            itinerary.save_stay(
                db,
                trip,
                dict(
                    destination_id=origin["id"],
                    title=item["title"],
                    location=row["location"],
                    confirmation_number=row["confirmation_number"],
                    checkin_day=day,
                    checkin_time=start,
                    checkout_day=end_day,
                    checkout_time=end,
                    status="Confirmed",
                    notes=row["notes"],
                ),
            )
        else:
            event = itinerary.normalize_event(
                db,
                trip,
                dict(
                    title=item["title"],
                    kind=kind,
                    day=day,
                    start=start,
                    end_day=end_day,
                    end=end,
                    origin_id=origin["id"] if origin else None,
                    destination_id=destination["id"] if destination else None,
                    location=row["location"],
                    notes=row["notes"],
                    status="Confirmed" if row["confirmation_number"] else "Tentative",
                    **{
                        k: item.get(k, "")
                        for k in (
                            "confirmation_number",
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
                ),
                types,
            )
            itinerary.write_event(db, tid, event)
            db.execute(
                "INSERT INTO changes(trip_id,detail) VALUES(?,?)",
                (tid, f"Agenda item added from {doc_name}: {item['title']}"),
            )
    except (ValueError, KeyError) as exc:
        problems.append(str(exc))
    return row


def review(db, trip, did, types):
    """The stored draft, checked against the trip as it is now. Saves nothing."""
    draft = stored(db, trip["id"], did)
    if not draft:
        return None
    doc = intake.get_doc(db, trip["id"], did)
    rows = []
    db.execute("SAVEPOINT agenda_preview")
    try:
        for i, item in enumerate(json.loads(draft["items"])):
            rows.append({"index": i, **_build(db, trip, item, types, doc["filename"])})
    finally:
        db.execute("ROLLBACK TO agenda_preview")
        db.execute("RELEASE agenda_preview")
    return {
        "rows": rows,
        "skipped": json.loads(draft["skipped"]),
        "model": draft["model"],
        "note": draft["note"],
        "created": draft["created"],
    }


def apply(db, trip, did, indices, types):
    """Save the selected draft items. Items with problems or duplicates are skipped."""
    if (
        not isinstance(indices, list)
        or not indices
        or any(type(i) is not int for i in indices)
        or len(indices) != len(set(indices))
    ):
        raise ValueError("Select at least one item")
    draft = stored(db, trip["id"], did)
    if not draft:
        raise ValueError("Draft the agenda items first")
    items = json.loads(draft["items"])
    if any(not 0 <= i < len(items) for i in indices):
        raise ValueError("Invalid selection")
    doc = intake.get_doc(db, trip["id"], did)
    added, failed, kinds = 0, [], set()
    for i in sorted(indices):
        db.execute("SAVEPOINT agenda_item")
        row = _build(db, trip, items[i], types, doc["filename"])
        if row["problems"] or row["existing"]:
            db.execute("ROLLBACK TO agenda_item")
            if row["problems"]:
                failed.append(f"{row['title']}: {row['problems'][0]}")
        else:
            added += 1
            kinds.add(row["kind"])
        db.execute("RELEASE agenda_item")
    if added and doc["status"] == "Pending":
        intake.review(
            db,
            trip["id"],
            did,
            {
                "action": "approve",
                "category": (
                    "Reservation"
                    if kinds <= {"Flight", "Lodging", "Car rental"}
                    else "Agenda"
                ),
            },
        )
    return {"added": added, "failed": failed}
