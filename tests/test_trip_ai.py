"""Trip assistant and AI agenda drafting, against a fake model server."""

import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import access_demo as access
import doc_reader
import doc_worker
import ai
import app
import assistant
import intake
import itinerary
from test_ai import FakeModelServer

CITIES = {
    "honolulu": {
        "label": "Honolulu, Hawaii, United States",
        "city": "Honolulu",
        "zone": "Pacific/Honolulu",
    },
    "naha": {"label": "Naha, Okinawa, Japan", "city": "Naha", "zone": "Asia/Tokyo"},
}


def fake_city_search(kind, query):
    key = query.split(",")[0].strip().lower()
    return [CITIES[key]] if key in CITIES else []


DRAFT = {
    "title": "Okinawa bookings",
    "category": "Reservation",
    "summary": "Flight UA 123 and Hotel Okinawa.",
    "items": [
        {
            "kind": "Flight",
            "title": "United 123 to Okinawa",
            "start_date": "2027-01-17",
            "start_time": "10:00",
            "end_date": "2027-01-18",
            "end_time": "14:30",
            "city": "Honolulu",
            "arrival_city": "Naha",
            "carrier": "United",
            "flight_number": "UA 123",
            "departure_airport": "HNL",
            "arrival_airport": "OKA",
            "confirmation_number": "ABC123",
        },
        {
            "kind": "Hotel",
            "title": "Hotel Okinawa",
            "start_date": "2027-01-18",
            "start_time": None,
            "end_date": "2027-01-21",
            "end_time": "null",
            "city": "Naha",
        },
        {
            "kind": "Tour",
            "title": "Snorkel tour",
            "start_date": "2027-01-19",
            "start_time": "9:00 AM",
            "city": "Naha",
            "location": "Maeda Point",
        },
        {
            "kind": "Event",
            "title": "Festival",
            "start_date": "2027-03-01",
            "start_time": "10:00",
            "city": "Naha",
        },
        {"kind": "Meal", "title": "Dinner with cousins", "start_date": "2027-01-20"},
        {
            "kind": "Event",
            "title": "Lost city visit",
            "start_date": "2027-01-20",
            "start_time": "08:00",
            "end_time": "09:00",
            "city": "Atlantis",
        },
        # A repeat of the tour, which is dropped from the draft.
        {
            "kind": "Tour",
            "title": "Snorkel Tour",
            "start_date": "2027-01-19",
            "start_time": "9:00 AM",
        },
        {"kind": "Event", "title": ""},
    ],
    "skipped": ["Maybe a day trip to Kouri Island"],
}


class TripAITest(unittest.TestCase):
    def setUp(self):
        self.server = FakeModelServer()
        self.addCleanup(self.server.close)
        ai._cache.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patches = [
            patch.object(app, "DB", Path(tmp.name) / "trip-ai.db"),
            patch.object(app, "ACCESS_DEMO", True),
            patch.object(doc_reader.location_reference, "search", fake_city_search),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        app.init()
        with app.connect() as db:
            ai.save(db, {"url": self.server.url, "default_model": "auto"})
            self.tid = db.execute(
                "INSERT INTO trips(title,destination,start_date,end_date,state) VALUES('Okinawa','Okinawa','2027-01-17','2027-01-24','Planning')"
            ).lastrowid
            db.execute(
                "INSERT INTO demo_trip_owners VALUES(?,'alex@example.invalid')",
                (self.tid,),
            )
            db.execute(
                "INSERT INTO demo_trip_grants VALUES(?,'casey@example.invalid','read',0)",
                (self.tid,),
            )
            itinerary.add_destination(
                db, self.tid, {"name": "Naha, Okinawa, Japan", "zone": "Asia/Tokyo"}
            )
            self.owner, _ = access.login(db, "alex@example.invalid")
            self.reader, _ = access.login(db, "casey@example.invalid")
            self.stranger, _ = access.login(db, "park@demo.now")

    def call(self, path, token, payload=None):
        result = []
        body = json.dumps(payload).encode() if payload is not None else b""
        h = SimpleNamespace(
            path=path,
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(len(body)),
                "Cookie": "waypoint_demo_session=" + token,
            },
            rfile=io.BytesIO(body),
            send=lambda code, data, *args, **kwargs: result.append((code, data)),
        )
        (app.Handler.do_POST if payload is not None else app.Handler.do_GET)(h)
        return result[0]

    def upload(self, text, name="plans.txt", purpose="plan"):
        with app.connect() as db:
            did, _ = intake.upload(
                db,
                self.tid,
                {
                    "filename": name,
                    "content": base64.b64encode(text.encode()).decode(),
                    "purpose": purpose,
                },
            )
            db.commit()
        return did

    def counts(self):
        with app.connect() as db:
            return [
                db.execute(
                    f"SELECT COUNT(*) FROM {t} WHERE trip_id=?", (self.tid,)
                ).fetchone()[0]
                for t in ("events", "hotel_stays", "destinations")
            ]

    def process(self, did):
        doc_worker.process(app.connect, app.TYPES, did)
        with app.connect() as db:
            return intake.get_doc(db, self.tid, did)

    def trip_doc(self, did, token=None):
        code, t = self.call(f"/api/trips/{self.tid}", token or self.owner)
        return next(d for d in t["documents"] if d["id"] == did)

    def test_dropped_document_adds_agenda_items(self):
        self.server.reply = DRAFT
        url = f"/api/trips/{self.tid}/documents"
        payload = {
            "filename": "bookings.txt",
            "content": base64.b64encode(b"UA 123 ... Hotel Okinawa").decode(),
        }
        self.assertEqual(self.call(url, self.reader, payload)[0], 403)
        self.assertEqual(self.call(url, self.stranger, payload)[0], 404)
        queued = []
        with patch.object(doc_worker, "enqueue", queued.append):
            code, data = self.call(url, self.owner, payload)
        self.assertEqual(code, 201)
        did = data["id"]
        self.assertEqual(queued, [did])
        self.assertEqual(self.trip_doc(did)["status"], "Processing")
        before = self.counts()

        doc = self.process(did)
        self.assertEqual(
            (doc["status"], doc["title"], doc["category"], doc["model"]),
            ("Approved", "Okinawa bookings", "Reservation", "big-text:70b"),
        )
        self.assertEqual(doc["summary"], "Flight UA 123 and Hotel Okinawa.")
        events, stays, places = self.counts()
        # Flight, tour, and the hotel (one stay, two check-in/out markers).
        self.assertEqual(
            (events - before[0], stays - before[1], places - before[2]), (4, 1, 1)
        )
        agenda = self.trip_doc(did)["agenda"]
        self.assertEqual(
            sorted(a["title"] for a in agenda["added"]),
            ["Hotel Okinawa", "Snorkel tour", "United 123 to Okinawa"],
        )
        reasons = {x["title"]: x["reason"] for x in agenda["not_added"]}
        self.assertIn("Outside the trip dates", reasons["Festival"])
        self.assertEqual(reasons["Dinner with cousins"], "No start time given")
        self.assertIn("Atlantis", reasons["Lost city visit"])
        self.assertTrue(
            next(x for x in agenda["not_added"] if x["title"] == "Festival")["row"][
                "outside_trip"
            ]
        )
        self.assertEqual(agenda["mentioned"], ["Maybe a day trip to Kouri Island"])
        with app.connect() as db:
            f = db.execute(
                "SELECT * FROM events WHERE trip_id=? AND kind='Flight'", (self.tid,)
            ).fetchone()
            self.assertEqual(
                (f["start_zone"], f["end_zone"], f["flight_number"], f["status"]),
                ("Pacific/Honolulu", "Asia/Tokyo", "UA 123", "Confirmed"),
            )
            self.assertEqual(f["start_utc"], "2027-01-17T20:00:00+00:00")
            tour = db.execute(
                "SELECT * FROM events WHERE trip_id=? AND title='Snorkel tour'",
                (self.tid,),
            ).fetchone()
            self.assertEqual((tour["start"], tour["end"]), ("09:00", "10:00"))
            # Changes are credited to the person who added the document.
            actors = {
                r[0]
                for r in db.execute(
                    "SELECT actor_email FROM changes WHERE trip_id=?", (self.tid,)
                )
            }
            self.assertEqual(actors, {"alex@example.invalid"})
        # Someone else on the trip sees the new items as unreviewed changes.
        code, t = self.call(f"/api/trips/{self.tid}", self.reader)
        self.assertGreater(t["unread_changes"], 0)
        code, t = self.call(f"/api/trips/{self.tid}", self.owner)
        self.assertEqual(t["unread_changes"], 0)

        # Reading again doesn't duplicate anything.
        base = f"/api/trips/{self.tid}/documents/{did}/"
        with patch.object(doc_worker, "enqueue", queued.append):
            self.assertEqual(self.call(base + "rescan", self.owner, {})[0], 200)
        self.assertEqual(self.trip_doc(did)["status"], "Processing")
        self.process(did)
        self.assertEqual(self.counts(), [events, stays, places])
        agenda = self.trip_doc(did)["agenda"]
        self.assertEqual(agenda["added"], [])
        self.assertEqual(
            sum(x["reason"] == "Already on the agenda" for x in agenda["not_added"]),
            3,
        )
        # Undo removes what the first reading added.
        with app.connect() as db:
            db.execute(
                "UPDATE document_agenda SET added=? WHERE document_id=?",
                (json.dumps(self.first_added(did, events)), did),
            )
            db.commit()
        self.assertEqual(self.call(base + "undo-agenda", self.reader, {})[0], 403)
        code, r = self.call(base + "undo-agenda", self.owner, {})
        self.assertEqual(r["removed"], 3)
        self.assertEqual(self.counts()[:2], before[:2])
        self.assertEqual(self.trip_doc(did)["agenda"]["added"], [])

        # Removing the document keeps nothing about it.
        self.call(base + "remove", self.owner, {})
        with app.connect() as db:
            self.assertIsNone(
                db.execute(
                    "SELECT 1 FROM document_agenda WHERE document_id=?", (did,)
                ).fetchone()
            )

    def first_added(self, did, _):
        with app.connect() as db:
            out = [
                {"kind": "event", "id": r["id"], "title": r["title"]}
                for r in db.execute(
                    "SELECT id,title FROM events WHERE trip_id=? AND reservation_id IS NULL AND deleted_at IS NULL",
                    (self.tid,),
                )
            ]
            out += [
                {"kind": "stay", "id": r["id"], "title": r["title"]}
                for r in db.execute(
                    "SELECT id,title FROM hotel_stays WHERE trip_id=?", (self.tid,)
                )
            ]
        return out

    def test_attachments_images_and_failures(self):
        self.server.reply = DRAFT
        with app.connect() as db:
            trip = db.execute("SELECT * FROM trips WHERE id=?", (self.tid,)).fetchone()
            eid = itinerary.write_event(
                db,
                self.tid,
                itinerary.normalize_event(
                    db,
                    trip,
                    {
                        "title": "Meeting with the mayor",
                        "kind": "Meeting",
                        "day": "2027-01-20",
                        "start": "10:00",
                        "end": "11:00",
                        "origin_id": 1,
                    },
                    app.TYPES,
                ),
            )
            db.commit()
            did, _ = intake.upload(
                db,
                self.tid,
                {
                    "filename": "mayor.txt",
                    "content": base64.b64encode(b"Mayor bio").decode(),
                    "purpose": "engagement",
                    "event_id": eid,
                },
            )
            db.commit()
        before = self.counts()
        doc = self.process(did)
        # Background material attached to an agenda item adds no agenda items.
        self.assertEqual(doc["status"], "Approved")
        self.assertEqual(self.counts(), before)
        self.assertIn(
            "reference material",
            self.server.posts("/api/chat")[-1][2]["messages"][0]["content"],
        )

        # The assistant sees the attachment as background for that agenda item.
        self.server.reply = {"answer": "Brief.", "sources": [f"D{did}"]}
        code, data = self.call(
            f"/api/trips/{self.tid}/assistant",
            self.owner,
            {"question": "Help me prepare for my meeting with the mayor"},
        )
        self.assertEqual(code, 200, data)
        sent = self.server.posts("/api/chat")[-1][2]["messages"]
        self.assertIn(
            f"attached to [E{eid}] Meeting with the mayor", sent[1]["content"]
        )
        self.assertIn("Mayor bio", sent[1]["content"])
        self.assertIn("General background", sent[0]["content"])

        # Images are read with the vision model first.
        png = b"\x89PNG\r\n\x1a\n" + b"pixels"
        did = self.upload_raw("boarding.png", png)
        self.server.reply = DRAFT
        doc = self.process(did)
        chats = self.server.posts("/api/chat")
        self.assertEqual(chats[-2][2]["model"], "small-vision:3b")
        self.assertIn("images", chats[-2][2]["messages"][0])
        self.assertEqual(chats[-1][2]["model"], "big-text:70b")
        self.assertIn("small-vision:3b", doc["extraction_note"])
        self.assertEqual(doc["status"], "Approved")

        # Failures are shown on the document.
        did = self.upload_raw("blank.txt", b"   ")
        doc = self.process(did)
        self.assertEqual(doc["status"], "Failed")
        self.assertIn("No readable text", doc["error"])
        did = self.upload_raw("odd.txt", b"Dinner at 7pm on Jan 20")
        self.server.reply = "I can't help with that."
        doc = self.process(did)
        self.assertEqual(doc["status"], "Failed")
        self.assertIn("did not return", doc["error"])

        # Long documents are read in parts.
        self.server.reply = {"title": "Notes", "items": [], "skipped": []}
        long_text = ("A line of trip notes that goes on for a while.\n" * 400) * 2
        did = self.upload_raw("long.txt", long_text.encode())
        calls = len(self.server.posts("/api/chat"))
        self.process(did)
        pieces = doc_reader._chunks(long_text)
        self.assertGreater(len(pieces), 1)
        self.assertEqual(len(self.server.posts("/api/chat")) - calls, len(pieces))

    def upload_raw(self, name, raw):
        with app.connect() as db:
            did, _ = intake.upload(
                db,
                self.tid,
                {"filename": name, "content": base64.b64encode(raw).decode()},
            )
            db.commit()
        return did

    def test_assistant_answers_from_trip_details(self):
        did = self.upload(
            "Beach house notes\nThe gate code is 4321.\nWi-Fi password: sunshine",
            name="house.txt",
            purpose="trip",
        )
        pending = self.upload(
            "Secret draft not yet saved", name="draft.txt", purpose="trip"
        )
        with app.connect() as db:
            db.execute("UPDATE documents SET status='Approved' WHERE id=?", (did,))
            trip = db.execute("SELECT * FROM trips WHERE id=?", (self.tid,)).fetchone()
            event = itinerary.normalize_event(
                db,
                trip,
                {
                    "title": "Snorkel tour",
                    "kind": "Tour",
                    "day": "2027-01-19",
                    "start": "09:00",
                    "end": "11:00",
                    "origin_id": 1,
                    "location": "Maeda Point",
                },
                app.TYPES,
            )
            eid = itinerary.write_event(db, self.tid, event)
            db.commit()
        self.server.reply = {
            "answer": "The gate code is 4321 [D%d]." % did,
            "sources": [f"D{did}", "E99999", f"E{eid}", "X1"],
        }
        url = f"/api/trips/{self.tid}/assistant"
        payload = {
            "question": "What's the gate code?",
            "history": [{"question": "Where do we snorkel?", "answer": "Maeda Point."}],
        }
        self.assertEqual(self.call(url, self.stranger, payload)[0], 404)
        code, data = self.call(url, self.reader, payload)  # Read-only can ask.
        self.assertEqual(code, 200, data)
        self.assertEqual(data["answer"], "The gate code is 4321.")
        self.assertEqual(
            [(s["kind"], s["id"]) for s in data["sources"]],
            [("document", did), ("event", eid)],
        )
        messages = self.server.posts("/api/chat")[-1][2]["messages"]
        context = messages[1]["content"]
        self.assertIn(f"[E{eid}] 2027-01-19 09:00 to 11:00 (Asia/Tokyo)", context)
        self.assertIn("Maeda Point", context)
        self.assertIn("The gate code is 4321.", context)
        self.assertIn("Alex Morgan", context)
        self.assertNotIn("Secret draft", context)  # Still being read: left out.
        self.assertEqual(messages[-1]["content"], "What's the gate code?")
        self.assertEqual(messages[-3]["content"], "Where do we snorkel?")

        # A plain-text reply is still used.
        self.server.reply = f"Snorkeling is at Maeda Point [E{eid}]."
        code, data = self.call(url, self.owner, {"question": "Snorkel?"})
        self.assertEqual(data["answer"], "Snorkeling is at Maeda Point.")
        self.assertEqual(data["sources"][0]["id"], eid)
        self.server.reply = f'Brief.\n\n**Sources**: ["E{eid}", "D{did}"]'
        code, data = self.call(url, self.owner, {"question": "Prep me"})
        self.assertEqual(data["answer"], "Brief.")
        self.assertEqual(
            [(s["kind"], s["id"]) for s in data["sources"]],
            [("event", eid), ("document", did)],
        )
        for bad in ({"question": ""}, {"question": "x" * 1001}, {}):
            self.assertEqual(self.call(url, self.owner, bad)[0], 400)
        self.assertIsNotNone(pending)

    def test_assistant_picks_relevant_excerpts_from_long_documents(self):
        filler = "Packing list: socks, shirts, chargers.\n" * 2000
        docs = [
            {
                "id": 1,
                "title": "Packing",
                "filename": "p.txt",
                "event_title": None,
                "source_text": filler + "Ferry to Zamami leaves at 08:30.\n" + filler,
            },
            {
                "id": 2,
                "title": "Snacks",
                "filename": "s.txt",
                "event_title": None,
                "source_text": "Short note about snacks.",
            },
        ]
        picked = assistant.select_excerpts(docs, "When does the ferry to Zamami leave?")
        text = "".join(picked.get(1, []))
        self.assertIn("Ferry to Zamami", text)
        self.assertLessEqual(
            sum(len(p) for v in picked.values() for p in v), assistant.DOCUMENT_BUDGET
        )


@unittest.skipUnless(
    doc_reader.location_reference.source_status("city") == "reference",
    "needs the GeoNames city catalog in reference-data/",
)
class CityMatchTest(unittest.TestCase):
    def test_qualified_city_names_pick_the_right_place(self):
        import sqlite3

        cases = {
            "Melbourne, FL": "America/New_York",
            "Melbourne, Florida, United States": "America/New_York",
            "Melbourne": "Australia/Melbourne",
            "Atlanta, GA": "America/New_York",
            "Honolulu, Oahu, HI": "Pacific/Honolulu",
            "Paris, TX": "America/Chicago",
            "Naha": "Asia/Tokyo",
        }
        for city, zone in cases.items():
            db = sqlite3.connect(":memory:")
            db.row_factory = sqlite3.Row
            db.execute(
                "CREATE TABLE destinations(id INTEGER PRIMARY KEY, trip_id INT, name TEXT, zone TEXT, position INT, UNIQUE(trip_id,name,zone))"
            )
            row, _ = doc_reader._place(db, 1, city)
            self.assertEqual(row["zone"], zone, city)
            # An existing destination is reused only when the qualifiers agree.
            if city == "Melbourne, FL":
                self.assertEqual(doc_reader._place(db, 1, "Melbourne, FL")[1], None)
                other, added = doc_reader._place(db, 1, "Melbourne, Victoria")
                self.assertEqual(other["zone"], "Australia/Melbourne")
                self.assertIsNotNone(added)
        self.assertEqual(doc_reader._place(db, 1, "Springfield, Nowhere"), (None, None))


class CityAtTest(unittest.TestCase):
    def test_where_you_are_follows_the_itinerary(self):
        import sqlite3

        import itinerary

        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.executescript(
            """CREATE TABLE destinations(id INTEGER PRIMARY KEY, trip_id INT, name TEXT, zone TEXT, position INT);
            CREATE TABLE hotel_stays(id INTEGER PRIMARY KEY, trip_id INT, destination_id INT, checkin_day TEXT, checkin_time TEXT, checkout_day TEXT, checkout_time TEXT, status TEXT DEFAULT 'Confirmed', deleted_at TEXT);
            CREATE TABLE events(id INTEGER PRIMARY KEY, trip_id INT, kind TEXT, day TEXT, start TEXT, end_day TEXT, end TEXT, origin_id INT, destination_id INT, status TEXT DEFAULT 'Confirmed', deleted_at TEXT);
            INSERT INTO destinations VALUES(1,1,'Honolulu','Pacific/Honolulu',1),(2,1,'Atlanta','America/New_York',2),(3,1,'Cocoa Beach','America/New_York',3);
            INSERT INTO events(trip_id,kind,day,start,end_day,end,origin_id,destination_id) VALUES
              (1,'Transit','2026-12-05','14:50','2026-12-05','15:50',3,3),
              (1,'Flight','2026-12-05','16:59','2026-12-06','06:31',1,2);
            INSERT INTO hotel_stays(trip_id,destination_id,checkin_day,checkin_time,checkout_day,checkout_time) VALUES(1,3,'2026-12-07','15:00','2026-12-10','11:00');"""
        )
        where = lambda d, t: itinerary.city_at(db, 1, d, t)["name"]
        # Before the first flight: its departure city (a local ride doesn't count).
        self.assertEqual(where("2026-12-05", "09:00"), "Honolulu")
        self.assertEqual(where("2026-12-06", "12:00"), "Atlanta")
        self.assertEqual(where("2026-12-08", "12:00"), "Cocoa Beach")


if __name__ == "__main__":
    unittest.main()
