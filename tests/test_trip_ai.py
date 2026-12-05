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
import agenda_draft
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
            patch.object(agenda_draft.location_reference, "search", fake_city_search),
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

    def test_agenda_draft_review_and_import(self):
        self.server.reply = DRAFT
        did = self.upload("Flight UA 123 ... Hotel Okinawa ... Snorkel tour ...")
        base = f"/api/trips/{self.tid}/documents/{did}/"
        self.assertEqual(self.call(base + "agenda-draft", self.reader, {})[0], 403)
        self.assertEqual(self.call(base + "agenda-draft", self.stranger, {})[0], 404)
        before = self.counts()
        code, draft = self.call(base + "agenda-draft", self.owner, {})
        self.assertEqual(code, 200, draft)
        self.assertEqual(self.counts(), before)  # Reviewing saves nothing.
        rows = {r["title"]: r for r in draft["rows"]}
        self.assertEqual(len(draft["rows"]), 6)
        self.assertEqual(draft["skipped"], ["Maybe a day trip to Kouri Island"])
        self.assertEqual(draft["model"], "big-text:70b")
        flight = rows["United 123 to Okinawa"]
        self.assertEqual(flight["problems"], [])
        self.assertEqual(flight["added_places"], ["Honolulu, Hawaii, United States"])
        hotel = rows["Hotel Okinawa"]
        self.assertEqual(hotel["kind"], "Lodging")
        self.assertEqual((hotel["start"], hotel["end"]), ("15:00", "11:00"))
        self.assertEqual(len(hotel["warnings"]), 2)
        tour = rows["Snorkel tour"]
        self.assertEqual((tour["start"], tour["end"]), ("09:00", "10:00"))
        self.assertIn("assuming one hour", tour["warnings"][0])
        self.assertIn("Outside the trip dates", rows["Festival"]["problems"][0])
        self.assertTrue(rows["Festival"]["outside_trip"])
        self.assertFalse(tour["outside_trip"])
        self.assertEqual(
            rows["Dinner with cousins"]["problems"], ["No start time given"]
        )
        self.assertIn("Atlantis", rows["Lost city visit"]["problems"][0])
        prompt = self.server.posts("/api/chat")[-1][2]["messages"][0]["content"]
        self.assertIn("nearest 2027-01-17", prompt)
        self.assertIn("Naha, Okinawa, Japan", prompt)

        # The stored draft is reused; "redo" asks the model again.
        calls = len(self.server.posts("/api/chat"))
        self.call(base + "agenda-draft", self.owner, {})
        self.assertEqual(len(self.server.posts("/api/chat")), calls)
        self.call(base + "agenda-draft", self.owner, {"redo": True})
        self.assertEqual(len(self.server.posts("/api/chat")), calls + 1)

        indices = [r["index"] for r in draft["rows"]]
        code, result = self.call(
            base + "agenda-import", self.owner, {"indices": indices}
        )
        self.assertEqual(code, 200, result)
        self.assertEqual(result["added"], 3)
        self.assertEqual(len(result["failed"]), 3)
        with app.connect() as db:
            f = db.execute(
                "SELECT * FROM events WHERE trip_id=? AND kind='Flight'", (self.tid,)
            ).fetchone()
            self.assertEqual(
                (f["start_zone"], f["end_zone"], f["flight_number"], f["status"]),
                ("Pacific/Honolulu", "Asia/Tokyo", "UA 123", "Confirmed"),
            )
            self.assertEqual(f["start_utc"], "2027-01-17T20:00:00+00:00")
            stay = db.execute(
                "SELECT * FROM hotel_stays WHERE trip_id=?", (self.tid,)
            ).fetchone()
            self.assertEqual(stay["checkout_day"], "2027-01-21")
            doc = intake.get_doc(db, self.tid, did)
            self.assertEqual((doc["status"], doc["category"]), ("Approved", "Agenda"))
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM destinations WHERE trip_id=?", (self.tid,)
                ).fetchone()[0],
                2,
            )
        code, again = self.call(base + "agenda-draft", self.owner, {})
        self.assertEqual(sum(r["existing"] for r in again["rows"]), 3)
        code, result = self.call(
            base + "agenda-import", self.owner, {"indices": indices}
        )
        self.assertEqual(result["added"], 0)
        for bad in ([], [99], ["0"], [0, 0], "0"):
            self.assertEqual(
                self.call(base + "agenda-import", self.owner, {"indices": bad})[0], 400
            )

        # Removing the document removes its draft.
        self.call(base + "remove", self.owner, {})
        with app.connect() as db:
            self.assertIsNone(agenda_draft.stored(db, self.tid, did))

    def test_agenda_draft_errors_and_long_documents(self):
        empty = self.upload(" ", name="empty.txt")
        code, data = self.call(
            f"/api/trips/{self.tid}/documents/{empty}/agenda-draft", self.owner, {}
        )
        self.assertEqual(code, 400)
        self.assertIn("No readable text", data["error"])
        self.server.reply = "I can't help with that."
        did = self.upload("Dinner at 7pm on Jan 20")
        code, data = self.call(
            f"/api/trips/{self.tid}/documents/{did}/agenda-draft", self.owner, {}
        )
        self.assertEqual(code, 400)
        self.assertIn("readable draft", data["error"])
        self.server.reply = {"items": [], "skipped": []}
        long_text = ("A line of trip notes that goes on for a while.\n" * 400) * 2
        did = self.upload(long_text, name="long.txt")
        calls = len(self.server.posts("/api/chat"))
        code, data = self.call(
            f"/api/trips/{self.tid}/documents/{did}/agenda-draft", self.owner, {}
        )
        self.assertEqual((code, data["rows"]), (200, []))
        self.assertEqual(
            len(self.server.posts("/api/chat")) - calls,
            len(agenda_draft._chunks(long_text)),
        )
        self.assertGreater(len(agenda_draft._chunks(long_text)), 1)
        self.assertTrue(
            all(len(c) <= agenda_draft.CHUNK for c in agenda_draft._chunks(long_text))
        )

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
            intake.review(
                db, self.tid, did, {"action": "approve", "category": "Reference"}
            )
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
        self.assertNotIn("Secret draft", context)  # Unsaved documents are left out.
        self.assertEqual(messages[-1]["content"], "What's the gate code?")
        self.assertEqual(messages[-3]["content"], "Where do we snorkel?")

        # A plain-text reply is still used.
        self.server.reply = f"Snorkeling is at Maeda Point [E{eid}]."
        code, data = self.call(url, self.owner, {"question": "Snorkel?"})
        self.assertEqual(data["answer"], "Snorkeling is at Maeda Point.")
        self.assertEqual(data["sources"][0]["id"], eid)
        for bad in ({"question": ""}, {"question": "x" * 1001}, {}):
            self.assertEqual(self.call(url, self.owner, bad)[0], 400)
        self.assertIsNotNone(pending)

    def test_assistant_picks_relevant_excerpts_from_long_documents(self):
        filler = "Packing list: socks, shirts, chargers.\n" * 2000
        docs = [
            {
                "id": 1,
                "source_text": filler + "Ferry to Zamami leaves at 08:30.\n" + filler,
            },
            {"id": 2, "source_text": "Short note about snacks."},
        ]
        picked = assistant.select_excerpts(docs, "When does the ferry to Zamami leave?")
        text = "".join(picked.get(1, []))
        self.assertIn("Ferry to Zamami", text)
        self.assertLessEqual(
            sum(len(p) for v in picked.values() for p in v), assistant.DOCUMENT_BUDGET
        )


@unittest.skipUnless(
    agenda_draft.location_reference.source_status("city") == "reference",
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
            row, _ = agenda_draft._place(db, 1, city)
            self.assertEqual(row["zone"], zone, city)
            # An existing destination is reused only when the qualifiers agree.
            if city == "Melbourne, FL":
                self.assertEqual(agenda_draft._place(db, 1, "Melbourne, FL")[1], None)
                other, added = agenda_draft._place(db, 1, "Melbourne, Victoria")
                self.assertEqual(other["zone"], "Australia/Melbourne")
                self.assertIsNotNone(added)
        self.assertEqual(
            agenda_draft._place(db, 1, "Springfield, Nowhere"), (None, None)
        )


if __name__ == "__main__":
    unittest.main()
