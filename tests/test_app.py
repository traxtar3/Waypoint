import json
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import urllib.error
import socket
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import access_demo
import app
import itinerary
import seed_benchmark


class ApiTest(unittest.TestCase):
    def test_multicity_and_date_line(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()
            with app.connect() as db:
                token, _ = access_demo.login(db, "alex@example.invalid")

            def post(path, payload):
                body = json.dumps(payload).encode()
                result = []
                h = SimpleNamespace(
                    path=path,
                    headers={
                        "Content-Type": "application/json",
                        "Content-Length": str(len(body)),
                        "Cookie": "hoku_session=" + token,
                    },
                    rfile=io.BytesIO(body),
                    send=lambda code, data: result.append((code, data)),
                )
                app.Handler.do_POST(h)
                return result[0]

            code, r = post(
                "/api/trips",
                {
                    "title": "Synthetic date-line test",
                    "start_date": "2027-01-01",
                    "end_date": "2027-01-10",
                    "destinations": [
                        {"name": "Fictional West", "zone": "Pacific/Honolulu"},
                        {"name": "Fictional East", "zone": "Pacific/Kiritimati"},
                        {"name": "Fictional Central", "zone": "UTC"},
                    ],
                },
            )
            self.assertEqual(code, 201)
            tid = r["id"]
            path = f"/api/trips/{tid}"
            with app.connect() as db:
                ids = [
                    r["id"]
                    for r in db.execute(
                        "SELECT id FROM destinations WHERE trip_id=? ORDER BY position",
                        (tid,),
                    )
                ]
            west, east, central = ids

            def flight(title, day, start, end_day, end, origin, dest):
                return post(
                    path + "/events",
                    {
                        "title": title,
                        "kind": "Flight",
                        "day": day,
                        "start": start,
                        "end_day": end_day,
                        "end": end,
                        "origin_id": origin,
                        "destination_id": dest,
                        "status": "Confirmed",
                        "confirmation_number": "DEMO-ABC",
                    },
                )

            self.assertEqual(
                flight(
                    "Date line forward",
                    "2027-01-02",
                    "09:00",
                    "2027-01-03",
                    "17:00",
                    west,
                    east,
                )[0],
                201,
            )
            self.assertEqual(
                flight(
                    "Date line backward",
                    "2027-01-06",
                    "17:00",
                    "2027-01-05",
                    "23:00",
                    east,
                    west,
                )[0],
                201,
            )
            self.assertEqual(
                flight(
                    "Impossible arrival",
                    "2027-01-06",
                    "17:00",
                    "2027-01-04",
                    "23:00",
                    east,
                    west,
                )[0],
                400,
            )
            self.assertEqual(
                flight(
                    "Overnight",
                    "2027-01-08",
                    "23:00",
                    "2027-01-09",
                    "03:00",
                    central,
                    central,
                )[0],
                201,
            )
            with app.connect() as db:
                flights = db.execute(
                    "SELECT * FROM events WHERE trip_id=? ORDER BY id", (tid,)
                ).fetchall()
                self.assertEqual(len(flights), 3)
                self.assertEqual(
                    (
                        itinerary.datetime.fromisoformat(flights[0]["end_utc"])
                        - itinerary.datetime.fromisoformat(flights[0]["start_utc"])
                    ).total_seconds(),
                    8 * 3600,
                )
                self.assertEqual(
                    (
                        itinerary.datetime.fromisoformat(flights[1]["end_utc"])
                        - itinerary.datetime.fromisoformat(flights[1]["start_utc"])
                    ).total_seconds(),
                    6 * 3600,
                )
                self.assertLess(flights[1]["end_day"], flights[1]["day"])
            hotel = {
                "title": "Fictional Inn",
                "destination_id": east,
                "checkin_day": "2027-01-03",
                "checkin_time": "18:00",
                "checkout_day": "2027-01-05",
                "checkout_time": "10:00",
                "confirmation_number": "DEMO-HOTEL",
            }
            status, r = post(path + "/hotel-stays", hotel)
            self.assertEqual(status, 201)
            sid = r["id"]
            hotel["id"] = sid
            hotel["checkout_time"] = "11:00"
            self.assertEqual(post(path + "/hotel-stays", hotel)[0], 201)
            with app.connect() as db:
                markers = db.execute(
                    "SELECT * FROM events WHERE trip_id=? AND reservation_id=? ORDER BY day,start",
                    (tid, sid),
                ).fetchall()
                self.assertEqual(len(markers), 2)
                self.assertEqual(markers[1]["start"], "11:00")
                self.assertEqual(markers[0]["confirmation_number"], "DEMO-HOTEL")
            self.assertEqual(
                post(
                    path + "/events",
                    {"id": markers[0]["id"], "title": "Invalid direct edit"},
                )[0],
                400,
            )
            with app.connect() as db:
                self.assertEqual(
                    db.execute(
                        "SELECT COUNT(*) FROM events WHERE trip_id=?", (tid,)
                    ).fetchone()[0],
                    5,
                )
                self.assertEqual(
                    db.execute(
                        "SELECT COUNT(*) FROM events WHERE trip_id=1 AND start_utc IS NULL"
                    ).fetchone()[0],
                    4,
                )

    def test_dst_validation(self):
        with self.assertRaisesRegex(ValueError, "does not exist"):
            itinerary.local_to_utc("2027-03-14", "02:30", "America/New_York")
        with self.assertRaisesRegex(ValueError, "repeats"):
            itinerary.local_to_utc("2027-11-07", "01:30", "America/New_York")
        a = itinerary.local_to_utc("2027-11-07", "01:30", "America/New_York", 0)
        b = itinerary.local_to_utc("2027-11-07", "01:30", "America/New_York", 1)
        self.assertEqual((b - a).total_seconds(), 3600)

    def test_notes_take_no_time_and_can_hold_a_place_for_a_file(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()
            with app.connect() as db:
                trip = db.execute("SELECT * FROM trips WHERE id=1").fetchone()
                dest = db.execute(
                    "SELECT id,zone FROM destinations WHERE trip_id=1 LIMIT 1"
                ).fetchone()
                note = {
                    "title": "Change clothes",
                    "kind": "Note",
                    "day": trip["start_date"],
                    "start": "17:30",
                    "end": "18:30",  # ignored: a note has no duration
                    "origin_id": dest["id"] if dest else "",
                    "needs_file": "1",
                }
                event = itinerary.normalize_event(db, trip, note, app.TYPES)
                self.assertEqual(
                    (
                        event["start"],
                        event["end"],
                        event["end_day"],
                        event["needs_file"],
                    ),
                    ("17:30", "17:30", trip["start_date"], 1),
                )
                self.assertEqual(event["start_utc"], event["end_utc"])
                eid = itinerary.write_event(db, 1, event)
                self.assertEqual(
                    db.execute(
                        "SELECT needs_file FROM events WHERE id=?", (eid,)
                    ).fetchone()[0],
                    1,
                )
                # Only notes may take no time, and only notes hold a place for a file.
                with self.assertRaises(ValueError):
                    itinerary.normalize_event(
                        db,
                        trip,
                        {**note, "kind": "Meeting", "end": "17:30"},
                        app.TYPES,
                    )
                meeting = itinerary.normalize_event(
                    db, trip, {**note, "kind": "Meeting"}, app.TYPES
                )
                self.assertEqual(meeting["needs_file"], 0)

    def test_activity_types_and_flight_details(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()
            with app.connect() as db:
                trip = db.execute("SELECT * FROM trips WHERE id=1").fetchone()
                base = {
                    "title": "Fictional event",
                    "day": "2027-02-11",
                    "start": "09:00",
                    "end": "10:00",
                }
                for kind in (
                    "Tour",
                    "Restaurant",
                    "Car rental",
                    "Event",
                    "Transportation",
                ):
                    event = itinerary.normalize_event(
                        db, trip, {**base, "kind": kind}, app.TYPES
                    )
                    self.assertEqual(event["kind"], kind)
                event = itinerary.normalize_event(
                    db,
                    trip,
                    {
                        **base,
                        "kind": "Flight",
                        "departure_terminal": "Sample T1",
                        "arrival_terminal": "Sample T2",
                        "departure_gate": "Demo gate",
                    },
                    app.TYPES,
                )
                eid = itinerary.write_event(db, 1, event)
                saved = db.execute(
                    "SELECT departure_terminal,arrival_terminal,departure_gate,arrival_gate FROM events WHERE id=?",
                    (eid,),
                ).fetchone()
                self.assertEqual(
                    tuple(saved), ("Sample T1", "Sample T2", "Demo gate", "")
                )

    def test_trip_lifecycle(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()
            with app.connect() as db:
                get = lambda: db.execute("SELECT * FROM trips WHERE id=1").fetchone()
                app.change_trip_lifecycle(
                    db, get(), {"action": "status", "state": "Complete"}
                )
                self.assertEqual(get()["state"], "Complete")
                app.change_trip_lifecycle(db, get(), {"action": "delete"})
                self.assertIsNotNone(get()["deleted_at"])
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM events WHERE trip_id=1"
                    ).fetchone()[0],
                    4,
                )
                with self.assertRaises(ValueError):
                    app.change_trip_lifecycle(
                        db, get(), {"action": "status", "state": "Planning"}
                    )
                app.change_trip_lifecycle(db, get(), {"action": "restore"})
                self.assertIsNone(get()["deleted_at"])
                self.assertEqual(get()["state"], "Complete")
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM changes WHERE trip_id=1"
                    ).fetchone()[0],
                    3,
                )
                with self.assertRaises(ValueError):
                    app.change_trip_lifecycle(
                        db, get(), {"action": "status", "state": "Unknown"}
                    )

    def test_confirmation_fields(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            tid = seed_benchmark.seed()
            with app.connect() as db:
                row = db.execute(
                    "SELECT confirmation_number,notes FROM events WHERE trip_id=? AND title='Outbound flight'",
                    (tid,),
                ).fetchone()
                self.assertEqual(row["confirmation_number"], "DEMO-A1")
                self.assertNotIn("DEMO-A1", row["notes"])
                db.execute(
                    "UPDATE events SET confirmation_number='',notes='Reservation: DEMO-X1; sample note' WHERE trip_id=? AND title='Outbound flight'",
                    (tid,),
                )
            app.init()
            with app.connect() as db:
                row = db.execute(
                    "SELECT confirmation_number,notes FROM events WHERE trip_id=? AND title='Outbound flight'",
                    (tid,),
                ).fetchone()
                self.assertEqual(tuple(row), ("DEMO-X1", "sample note"))

    def test_database_initialization_and_persistence(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()
            with app.connect() as db:
                self.assertEqual(
                    db.execute("SELECT count(*) FROM trips").fetchone()[0], 1
                )
                self.assertEqual(
                    db.execute("SELECT count(*) FROM events").fetchone()[0], 4
                )
                db.execute("UPDATE trips SET title=? WHERE id=1", ("Edited demo",))
            app.init()
            with app.connect() as db:
                self.assertEqual(
                    db.execute("SELECT title FROM trips WHERE id=1").fetchone()[0],
                    "Edited demo",
                )

    def test_validation(self):
        self.assertEqual(app.clock("09:00"), "09:00")
        with self.assertRaises(ValueError):
            app.clock("25:00")
        with self.assertRaises(ValueError):
            app.date("2027-02-30")

    def test_workflow(self):
        with tempfile.TemporaryDirectory() as temp:
            with socket.socket() as s:
                try:
                    s.bind(("127.0.0.1", 0))
                except PermissionError:
                    self.skipTest("Execution environment blocks local socket binding")
                port = s.getsockname()[1]
            env = {
                **os.environ,
                "HOKU_DB": str(Path(temp) / "test.db"),
                "HOKU_PORT": str(port),
            }
            proc = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve().parents[1] / "app.py")],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            cookie = {}

            def request(path, data=None):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=json.dumps(data).encode() if data else None,
                    headers={"Content-Type": "application/json", **cookie},
                )
                with urllib.request.urlopen(req, timeout=2) as r:
                    if path == "/api/demo-session":
                        cookie["Cookie"] = r.headers["Set-Cookie"].split(";")[0]
                    return json.load(r)

            try:
                for _ in range(50):
                    try:
                        request("/api/health")
                        break
                    except OSError:
                        time.sleep(0.05)
                # Nothing about trips is available without signing in.
                for signed_out in (
                    lambda: request("/api/trips"),
                    lambda: request("/api/trips/1/events", {"title": "No"}),
                ):
                    with self.assertRaises(urllib.error.HTTPError) as cm:
                        signed_out()
                    self.assertEqual(cm.exception.code, 401)
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    request("/api/trips/1")
                self.assertEqual(cm.exception.code, 404)
                request("/api/demo-session", {"email": "alex@example.invalid"})
                self.assertEqual(len(request("/api/trips")), 1)
                trip = request(
                    "/api/trips",
                    {
                        "title": "Example",
                        "destination": "Sample City",
                        "start_date": "2027-01-01",
                        "end_date": "2027-01-02",
                    },
                )["id"]
                path = f"/api/trips/{trip}"
                request(
                    path + "/access",
                    {
                        "email": "casey@example.invalid",
                        "permission": "edit",
                        "attendee": True,
                    },
                )
                event = {
                    "title": "Example workshop",
                    "kind": "Meeting",
                    "day": "2027-01-01",
                    "start": "09:00",
                    "end": "10:00",
                    "confirmation_number": "DEMO-TEST",
                }
                request(path + "/events", event)
                detail = request(path)
                self.assertIn(
                    "casey@example.invalid", [a["email"] for a in detail["attendees"]]
                )
                before = len(detail["changes"])
                self.assertEqual(
                    detail["events"][0]["confirmation_number"], "DEMO-TEST"
                )
                event["id"] = detail["events"][0]["id"]
                event["start"] = "08:00"
                event["confirmation_number"] = "DEMO-UPDATE"
                request(path + "/events", event)
                detail = request(path)
                self.assertEqual(detail["events"][0]["start"], "08:00")
                self.assertEqual(len(detail["changes"]), before + 1)
                self.assertEqual(
                    detail["events"][0]["confirmation_number"], "DEMO-UPDATE"
                )
                event["end"] = "07:00"
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    request(path + "/events", event)
                self.assertEqual(cm.exception.code, 400)
            finally:
                proc.terminate()
                proc.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
