"""Review workflow demonstration for the shipped fictional civilian sources only."""

import hashlib
import intake
import itinerary

ARTS = "b8614de15559f085e1c617fa45d0faf8e448caab1c3fea3e004d2da07f5169f0"
GARDEN = "5568d8ecaee1242ccdfb34105e0bba6c172b102f2ca1bbe84c70be5d683812cb"
FLIGHT = "67a83644fbc15d1f053690101412d748fbdf5b49b947acc9d43010eee867ad0b"
# Verified alternate copy of the same synthetic fixture, exported by Library.
FLIGHT_HASHES = {
    FLIGHT,
    "0101c4101762d5d4c4a8f37de8059833310c025e5b9f7c653c2a5f8ae3533192",
}
FLIGHT_TEXT_HASH = "4eb386c83e84607e7b8aa19dc65baf86f23bdcf884e1f421333ac7be738b8823"
CRAFT = "3d3ac1683469f30d18f578dea316a1006ba38b1d1298048ce72e7152da108533"
FIXTURES = {
    ARTS: [
        ("2027-03-08", "08:30", "09:00", "Registration and refreshments", "Lobby"),
        ("2027-03-08", "09:00", "09:45", "Welcome and program overview", "Room A"),
        ("2027-03-08", "10:00", "11:00", "Inclusive arts workshop", "Room A"),
        ("2027-03-08", "11:15", "12:00", "Volunteer engagement panel", "Room B"),
        ("2027-03-08", "12:00", "13:00", "Lunch break", "Atrium"),
        ("2027-03-08", "13:00", "14:00", "Community project planning", "Room A"),
        ("2027-03-08", "14:15", "14:45", "Closing discussion", "Room A"),
    ],
    GARDEN: [
        ("2027-03-10", "08:45", "09:15", "Check-in", "Main foyer"),
        ("2027-03-10", "09:15", "10:00", "Opening remarks", "Glasshouse auditorium"),
        ("2027-03-10", "10:30", "11:45", "Native plant workshop", "Teaching garden"),
        ("2027-03-10", "13:00", "14:00", "Soil health discussion", "Studio 2"),
        ("2027-03-10", "14:15", "15:00", "Group reflection", "Studio 2"),
        ("2027-03-11", "09:00", "10:15", "Water-wise gardening", "Studio 1"),
        ("2027-03-11", "10:30", "11:30", "Seed exchange", "Courtyard"),
        ("2027-03-11", "11:30", "12:30", "Lunch", "Cafe"),
        ("2027-03-11", "13:00", "14:00", "Project showcase", "Auditorium"),
    ],
}


def migrate(db):
    db.execute(
        """CREATE TABLE IF NOT EXISTS fixture_agenda_imports(
        document_id INTEGER NOT NULL REFERENCES documents(id), row_index INTEGER NOT NULL,
        event_id INTEGER NOT NULL REFERENCES events(id), PRIMARY KEY(document_id,row_index))"""
    )


def supported(doc):
    return (
        doc["purpose"] == "plan"
        and doc["status"] != "Rejected"
        and doc["sha256"] in {*FIXTURES, *FLIGHT_HASHES, CRAFT}
    )


def review_complete(db, doc):
    if doc["purpose"] != "plan" or doc["status"] != "Approved":
        return False
    count = (
        2
        if doc["sha256"] in FLIGHT_HASHES
        else 3 if doc["sha256"] == CRAFT else len(FIXTURES.get(doc["sha256"], []))
    )
    if not count:
        return True
    return (
        db.execute(
            "SELECT COUNT(*) FROM fixture_agenda_imports WHERE document_id=?",
            (doc["id"],),
        ).fetchone()[0]
        >= count
    )


def preview(db, trip, did, types):
    tid = trip["id"]
    doc = intake.get_doc(db, tid, did)
    if not doc["source_integrity"] or not supported(doc):
        raise ValueError(
            "Agenda import demonstration is limited to the supplied fictional sources."
        )
    if not doc["source_text"]:
        intake.refresh_extraction(db, tid, did)
        doc = intake.get_doc(db, tid, did)
    if not doc["source_text"]:
        raise ValueError("PDF text extraction failed.")
    if db.execute("SELECT 1 FROM destinations WHERE trip_id=?", (tid,)).fetchone():
        raise ValueError(
            "Use a fictional demo trip without assigned destinations for this test."
        )
    if doc["sha256"] == CRAFT:
        if hashlib.sha256(doc["source_text"].encode()).hexdigest() != CRAFT:
            raise ValueError(
                "Fictional workshop source does not match the verified fixture."
            )
        rows = []
        unscheduled = []
        for line in doc["source_text"].splitlines()[2:]:
            day, interval, title, room = (part.strip() for part in line.split("|"))
            if interval == "TBD":
                unscheduled.append(title + " — time TBD")
                continue
            start, end = interval.split("–")
            event = itinerary.normalize_event(
                db,
                trip,
                dict(
                    title=title,
                    kind="Event",
                    day=day,
                    start=start,
                    end=end,
                    location=room,
                    status="Tentative",
                    notes="Fictional workshop fixture",
                ),
                types,
            )
            index = len(rows)
            existing = (
                db.execute(
                    "SELECT 1 FROM fixture_agenda_imports WHERE document_id=? AND row_index=?",
                    (did, index),
                ).fetchone()
                or db.execute(
                    "SELECT 1 FROM events WHERE trip_id=? AND title=? AND day=? AND start=? AND end=?",
                    (tid, title, day, start, end),
                ).fetchone()
            )
            rows.append(dict(index=index, event=event, existing=bool(existing)))
        return {"rows": rows, "unscheduled": unscheduled}
    if doc["sha256"] in FLIGHT_HASHES:
        if hashlib.sha256(doc["source_text"].encode()).hexdigest() != FLIGHT_TEXT_HASH:
            raise ValueError(
                "Fictional booking text does not match the verified fixture."
            )
        source = doc["source_text"]
        rows = []
        if not all(
            s in source
            for s in (
                "Maple Example Air",
                "Booking reference: DEMO7A",
                "Status: Confirmed (demo)",
            )
        ):
            raise ValueError("Fictional booking does not match extracted text.")
        for i, (
            number,
            day,
            start,
            sz,
            dep,
            end_day,
            end,
            ez,
            arr,
            dt,
            dg,
            at,
            ag,
        ) in enumerate(
            [
                (
                    "ME 101",
                    "2027-02-10",
                    "18:00",
                    "UTC",
                    "DEMO-N",
                    "2027-02-11",
                    "00:00",
                    "Etc/GMT-2",
                    "DEMO-S",
                    "A",
                    "1",
                    "B",
                    "2",
                ),
                (
                    "ME 102",
                    "2027-02-12",
                    "14:00",
                    "Etc/GMT-2",
                    "DEMO-S",
                    "2027-02-12",
                    "16:30",
                    "UTC",
                    "DEMO-N",
                    "B",
                    "3",
                    "A",
                    "4",
                ),
            ]
        ):
            evidence = (
                number,
                f"Departure: {day} {start} {sz} | {dep}",
                f"Arrival: {end_day} {end} {ez} | {arr}",
                f"Terminal {dt} | Gate {dg}",
                f"Terminal {at} | Gate {ag}",
            )
            if not all(s in source for s in evidence):
                raise ValueError("Fictional flight does not match extracted text.")
            event = itinerary.normalize_event(
                db,
                trip,
                dict(
                    title=f"Maple Example Air {number}",
                    kind="Flight",
                    day=day,
                    start=start,
                    end_day=end_day,
                    end=end,
                    start_zone=sz,
                    end_zone=ez,
                    carrier="Maple Example Air",
                    flight_number=number,
                    departure_airport=dep,
                    arrival_airport=arr,
                    departure_terminal=dt,
                    departure_gate=dg,
                    arrival_terminal=at,
                    arrival_gate=ag,
                    confirmation_number="DEMO7A",
                    status="Confirmed",
                    notes="Fictional booking fixture",
                ),
                types,
            )
            existing = (
                db.execute(
                    "SELECT 1 FROM fixture_agenda_imports WHERE document_id=? AND row_index=?",
                    (did, i),
                ).fetchone()
                or db.execute(
                    "SELECT 1 FROM events WHERE trip_id=? AND kind=? AND carrier=? AND flight_number=? AND day=? AND start=?",
                    (tid, "Flight", event["carrier"], number, day, start),
                ).fetchone()
            )
            rows.append(dict(index=i, event=event, existing=bool(existing)))
        return {"rows": rows, "unscheduled": []}
    venue = (
        "Fictional Northport Community Hall"
        if doc["sha256"] == ARTS
        else "Fictional Riverbend Botanical Center"
    )
    rows = []
    for i, (day, start, end, title, room) in enumerate(FIXTURES[doc["sha256"]]):
        if not all(v in doc["source_text"] for v in (start + "-" + end, title, room)):
            raise ValueError("Fixture does not match extracted text.")
        event = itinerary.normalize_event(
            db,
            trip,
            dict(
                title=title,
                kind="Event",
                day=day,
                start=start,
                end=end,
                location=f"{venue} · {room}",
                status="Tentative",
                notes="Fictional PDF: " + doc["filename"],
            ),
            types,
        )
        existing = (
            db.execute(
                "SELECT 1 FROM fixture_agenda_imports WHERE document_id=? AND row_index=?",
                (did, i),
            ).fetchone()
            or db.execute(
                "SELECT 1 FROM events WHERE trip_id=? AND title=? AND day=? AND start=? AND end=?",
                (tid, title, day, start, end),
            ).fetchone()
        )
        rows.append(dict(index=i, event=event, existing=bool(existing)))
    return {
        "rows": rows,
        "unscheduled": (
            ["Optional garden tour — time TBD"] if doc["sha256"] == GARDEN else []
        ),
    }


def apply(db, trip, did, indices, types):
    if (
        not isinstance(indices, list)
        or not indices
        or any(type(i) is not int for i in indices)
        or len(indices) != len(set(indices))
    ):
        raise ValueError("Select at least one agenda item.")
    rows = {r["index"]: r for r in preview(db, trip, did, types)["rows"]}
    if any(i not in rows for i in indices):
        raise ValueError("Invalid fixture selection.")
    added = 0
    for i in indices:
        row = rows[i]
        if row["existing"]:
            continue
        eid = itinerary.write_event(db, trip["id"], row["event"])
        db.execute("INSERT INTO fixture_agenda_imports VALUES(?,?,?)", (did, i, eid))
        added += 1
        db.execute(
            "INSERT INTO changes(trip_id,detail) VALUES(?,?)",
            (trip["id"], "Added fictional fixture item: " + row["event"]["title"]),
        )
    doc = intake.get_doc(db, trip["id"], did)
    if doc["status"] == "Pending":
        intake.review(
            db,
            trip["id"],
            did,
            {
                "action": "approve",
                "category": (
                    "Reservation" if doc["sha256"] in FLIGHT_HASHES else "Agenda"
                ),
            },
        )
    return {"added": added}
