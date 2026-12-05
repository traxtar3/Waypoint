import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import app
import intake
import fixture_agenda


class IntakeTest(unittest.TestCase):
    def test_document_type_recognition_unseen_civilian_samples(self):
        cases = [
            (
                "Community pottery workshop agenda. Registration and closing remarks.",
                "Agenda",
            ),
            (
                "Hotel reservation confirmation. Booking reference: SAMPLE. Receipt.",
                "Reservation",
            ),
            (
                "Subject: Craft club announcement. Dear members, please reply. Regards.",
                "Correspondence",
            ),
            ("Gardening handbook. Instructions for planting seedlings.", "Reference"),
        ]
        for source, category in cases:
            self.assertEqual(
                intake.recognize_document(source, "sample.txt"),
                {"category": category, "state": "recognized"},
            )
        self.assertEqual(
            intake.recognize_document("Random notes", "sample.txt")["state"],
            "uncertain",
        )
        self.assertEqual(
            intake.recognize_document("", "scan.pdf")["state"], "unreadable"
        )
        self.assertEqual(
            intake.recognize_document(
                "Workshop agenda with registration. Reservation confirmation with booking reference.",
                "sample.pdf",
            )["state"],
            "uncertain",
        )

    def test_recognition_does_not_grant_agenda_import(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()
            with app.connect() as db:
                raw = b"Community workshop agenda. Registration and closing remarks."
                did, _ = intake.upload(
                    db,
                    1,
                    {
                        "filename": "unseen-sample.txt",
                        "content": base64.b64encode(raw).decode(),
                        "non_sensitive": True,
                        "purpose": "plan",
                    },
                )
                doc = intake.get_doc(db, 1, did)
                self.assertEqual(doc["recognition"]["category"], "Agenda")
                self.assertFalse(fixture_agenda.supported(doc))
                self.assertEqual(
                    db.execute(
                        "SELECT status FROM documents WHERE id=?", (did,)
                    ).fetchone()[0],
                    "Pending",
                )
                self.assertEqual(
                    db.execute(
                        "SELECT original FROM documents WHERE id=?", (did,)
                    ).fetchone()[0],
                    raw,
                )

    def test_recognition_on_civilian_pdf_fixtures(self):
        root = Path(__file__).resolve().parents[1] / "fixtures"
        for name, category in [
            ("faux-agenda-01-community-arts-forum.pdf", "Agenda"),
            ("faux-agenda-02-garden-symposium.pdf", "Agenda"),
            ("faux-flight-confirmation.pdf", "Reservation"),
        ]:
            source, _ = intake.extract(name, (root / name).read_bytes())
            self.assertEqual(
                intake.recognize_document(source, name),
                {"category": category, "state": "recognized"},
            )

    def test_new_fictional_workshop_review_partial_and_source_retention(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()
            with app.connect() as db:
                tid = db.execute(
                    "INSERT INTO trips(title,destination,start_date,end_date,state) VALUES('Fictional workshop','Example Town','2027-03-08','2027-03-09','Planning')"
                ).lastrowid
                trip = db.execute("SELECT * FROM trips WHERE id=?", (tid,)).fetchone()
                f = (
                    Path(__file__).resolve().parents[1]
                    / "fixtures"
                    / "faux-agenda-04-craft-workshop.txt"
                )
                raw = f.read_bytes()
                payload = {
                    "filename": f.name,
                    "content": base64.b64encode(raw).decode(),
                    "non_sensitive": True,
                    "purpose": "plan",
                }
                did, duplicate = intake.upload(db, tid, payload)
                self.assertFalse(duplicate)
                preview = fixture_agenda.preview(db, trip, did, app.TYPES)
                self.assertEqual(len(preview["rows"]), 3)
                self.assertEqual(
                    preview["unscheduled"], ["Optional supply exchange — time TBD"]
                )
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM events WHERE trip_id=?", (tid,)
                    ).fetchone()[0],
                    0,
                )
                self.assertEqual(
                    fixture_agenda.apply(db, trip, did, [0], app.TYPES)["added"], 1
                )
                self.assertFalse(
                    fixture_agenda.review_complete(db, intake.get_doc(db, tid, did))
                )
                self.assertEqual(
                    fixture_agenda.apply(db, trip, did, [0, 1, 2], app.TYPES)["added"],
                    2,
                )
                self.assertTrue(
                    fixture_agenda.review_complete(db, intake.get_doc(db, tid, did))
                )
                self.assertEqual(
                    fixture_agenda.apply(db, trip, did, [0, 1, 2], app.TYPES)["added"],
                    0,
                )
                self.assertEqual(intake.upload(db, tid, payload), (did, True))
                self.assertEqual(
                    db.execute(
                        "SELECT original FROM documents WHERE id=?", (did,)
                    ).fetchone()[0],
                    raw,
                )

    def test_fictional_flight_confirmation_import(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()
            with app.connect() as db:
                trip = db.execute("SELECT * FROM trips WHERE id=1").fetchone()
                f = (
                    Path(__file__).resolve().parents[1]
                    / "fixtures"
                    / "faux-flight-confirmation.pdf"
                )
                did, _ = intake.upload(
                    db,
                    1,
                    {
                        "filename": f.name,
                        "content": base64.b64encode(f.read_bytes()).decode(),
                        "non_sensitive": True,
                        "purpose": "plan",
                    },
                )
                rows = fixture_agenda.preview(db, trip, did, app.TYPES)["rows"]
                self.assertEqual(len(rows), 2)
                outbound = rows[0]["event"]
                self.assertEqual(outbound["kind"], "Flight")
                self.assertEqual(outbound["end_day"], "2027-02-11")
                self.assertEqual(outbound["confirmation_number"], "DEMO7A")
                self.assertEqual(outbound["departure_terminal"], "A")
                self.assertEqual(outbound["arrival_gate"], "2")
                from datetime import datetime

                self.assertEqual(
                    (
                        datetime.fromisoformat(outbound["end_utc"])
                        - datetime.fromisoformat(outbound["start_utc"])
                    ).total_seconds(),
                    4 * 3600,
                )
                self.assertEqual(
                    db.execute(
                        "SELECT COUNT(*) FROM events WHERE trip_id=1 AND kind='Flight'"
                    ).fetchone()[0],
                    0,
                )
                self.assertEqual(
                    fixture_agenda.apply(db, trip, did, [0, 1], app.TYPES)["added"], 2
                )
                self.assertTrue(
                    fixture_agenda.review_complete(db, intake.get_doc(db, 1, did))
                )
                self.assertEqual(
                    fixture_agenda.apply(db, trip, did, [0, 1], app.TYPES)["added"], 0
                )
                self.assertEqual(intake.get_doc(db, 1, did)["category"], "Reservation")
                self.assertEqual(
                    db.execute(
                        "SELECT original FROM documents WHERE id=?", (did,)
                    ).fetchone()[0],
                    f.read_bytes(),
                )

    def test_reupload_removed_document(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()
            with app.connect() as db:
                payload = {
                    "filename": "sample.txt",
                    "content": base64.b64encode(b"Fictional note").decode(),
                    "non_sensitive": True,
                    "purpose": "trip",
                }
                did, _ = intake.upload(db, 1, payload)
                intake.review(db, 1, did, {"action": "approve"})
                intake.document_lifecycle(db, 1, did, "remove")
                self.assertIsNone(
                    db.execute("SELECT id FROM documents WHERE id=?", (did,)).fetchone()
                )
                did, duplicate = intake.upload(db, 1, {**payload, "purpose": "plan"})
                self.assertFalse(duplicate)
                restored = intake.get_doc(db, 1, did)
                self.assertEqual(
                    (restored["purpose"], restored["status"]), ("plan", "Pending")
                )
                self.assertEqual(intake.upload(db, 1, payload), (did, True))
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM documents WHERE trip_id=1"
                    ).fetchone()[0],
                    1,
                )

    def test_fictional_agenda_review_and_import(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()
            with app.connect() as db:
                tid = db.execute(
                    "INSERT INTO trips(title,destination,start_date,end_date,state) VALUES('Fixture test','Fictional Northport','2027-03-08','2027-03-12','Planning')"
                ).lastrowid
                trip = db.execute("SELECT * FROM trips WHERE id=?", (tid,)).fetchone()
                root = Path(__file__).resolve().parents[1] / "fixtures"
                for filename, count in [
                    ("faux-agenda-01-community-arts-forum.pdf", 7),
                    ("faux-agenda-02-garden-symposium.pdf", 9),
                ]:
                    raw = (root / filename).read_bytes()
                    did, _ = intake.upload(
                        db,
                        tid,
                        {
                            "filename": filename,
                            "content": base64.b64encode(raw).decode(),
                            "non_sensitive": True,
                            "purpose": "plan",
                        },
                    )
                    rows = fixture_agenda.preview(db, trip, did, app.TYPES)["rows"]
                    self.assertEqual(len(rows), count)
                    indices = [r["index"] for r in rows]
                    self.assertEqual(
                        fixture_agenda.apply(db, trip, did, indices, app.TYPES)[
                            "added"
                        ],
                        count,
                    )
                    self.assertEqual(
                        fixture_agenda.apply(db, trip, did, indices, app.TYPES)[
                            "added"
                        ],
                        0,
                    )
                    self.assertEqual(intake.get_doc(db, tid, did)["status"], "Approved")
                other, _ = intake.upload(
                    db,
                    tid,
                    {
                        "filename": "other.txt",
                        "content": base64.b64encode(b"Other material").decode(),
                        "non_sensitive": True,
                        "purpose": "plan",
                    },
                )
                with self.assertRaises(ValueError):
                    fixture_agenda.preview(db, trip, other, app.TYPES)

    def test_pdf_fixture_extraction(self):
        root = Path(__file__).resolve().parents[1] / "fixtures"
        for name, expected in [
            (
                "faux-agenda-01-community-arts-forum.pdf",
                "Registration and refreshments",
            ),
            ("faux-agenda-02-garden-symposium.pdf", "Project showcase"),
        ]:
            source, note = intake.extract(name, (root / name).read_bytes())
            self.assertIn(expected, source, note)

    def test_direct_document_storage(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()

            def post(payload):
                body = json.dumps(payload).encode()
                result = []
                h = SimpleNamespace(
                    path="/api/trips/1/documents",
                    headers={
                        "Content-Type": "application/json",
                        "Content-Length": str(len(body)),
                    },
                    rfile=io.BytesIO(body),
                    send=lambda code, data: result.append((code, data)),
                )
                app.Handler.do_POST(h)
                return result[0]

            for purpose, event_id in [
                ("trip", None),
                ("engagement", 2),
                ("plan", None),
            ]:
                payload = {
                    "filename": purpose + ".txt",
                    "content": base64.b64encode(
                        ("Fictional " + purpose).encode()
                    ).decode(),
                    "non_sensitive": True,
                    "purpose": purpose,
                    "event_id": event_id,
                    "store_now": True,
                }
                code, result = post(payload)
                self.assertEqual(code, 201)
                with app.connect() as db:
                    self.assertEqual(
                        intake.get_doc(db, 1, result["id"])["status"],
                        "Pending" if purpose == "plan" else "Approved",
                    )
                self.assertEqual(
                    post(payload), (200, {"id": result["id"], "duplicate": True})
                )

    def test_remove_permanently_deletes_source_and_proposals(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()
            with app.connect() as db:
                raw = b"Fictional reference"
                did, _ = intake.upload(
                    db,
                    1,
                    {
                        "filename": "sample.txt",
                        "content": base64.b64encode(raw).decode(),
                        "non_sensitive": True,
                    },
                )
                intake.review(db, 1, did, {"action": "approve"})
                intake.add_proposals(
                    db,
                    1,
                    did,
                    [
                        {
                            "kind": "Question",
                            "title": "Reference",
                            "detail": "Review the reference",
                            "evidence": "Fictional reference",
                        }
                    ],
                )
                with self.assertRaises(ValueError):
                    intake.document_lifecycle(db, 999, did, "remove")
                intake.document_lifecycle(db, 1, did, "remove")
                self.assertEqual(intake.list_docs(db, 1), [])
                self.assertEqual(intake.list_proposals(db, 1), [])
                with self.assertRaises(ValueError):
                    intake.get_doc(db, 1, did)
                with self.assertRaises(ValueError):
                    intake.document_lifecycle(db, 1, did, "restore")
                self.assertIsNone(
                    db.execute(
                        "SELECT original FROM documents WHERE id=?", (did,)
                    ).fetchone()
                )
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM preparation_proposals WHERE document_id=?",
                        (did,),
                    ).fetchone()[0],
                    0,
                )

    def test_intake_routing_and_images(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()
            with app.connect() as db:
                base = {
                    "filename": "synthetic.txt",
                    "content": base64.b64encode(
                        b"Fictional workshop material"
                    ).decode(),
                    "non_sensitive": True,
                    "purpose": "engagement",
                    "event_id": 2,
                    "instruction": "Summarize the topic.",
                }
                with self.assertRaises(ValueError):
                    intake.upload(db, 1, {**base, "event_id": 999})
                did, _ = intake.upload(db, 1, base)
                d = intake.get_doc(db, 1, did)
                self.assertEqual(
                    (
                        d["purpose"],
                        d["event_id"],
                        d["instruction"],
                        d["source_integrity"],
                    ),
                    ("engagement", 2, "Summarize the topic.", True),
                )
                self.assertEqual(
                    intake.upload(db, 1, {**base, "purpose": "plan"}), (did, True)
                )
                self.assertEqual(intake.get_doc(db, 1, did)["purpose"], "engagement")
                raw = b"\x89PNG\r\n\x1a\n" + b"fictional fixture"
                image_id, _ = intake.upload(
                    db,
                    1,
                    {
                        "filename": "sample.png",
                        "content": base64.b64encode(raw).decode(),
                        "non_sensitive": True,
                        "purpose": "plan",
                    },
                )
                self.assertIn("OCR", intake.get_doc(db, 1, image_id)["extraction_note"])
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM events WHERE trip_id=1"
                    ).fetchone()[0],
                    4,
                )

    def test_preparation_proposals(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()
            with app.connect() as db:
                raw = b"Fictional workshop: discuss accessibility and volunteer engagement."
                did, _ = intake.upload(
                    db,
                    1,
                    {
                        "filename": "sample.txt",
                        "content": base64.b64encode(raw).decode(),
                        "non_sensitive": True,
                    },
                )
                value = {
                    "kind": "Talking point",
                    "title": "Accessibility",
                    "detail": "Discuss accessibility.",
                    "evidence": "discuss accessibility and volunteer engagement",
                }
                with self.assertRaises(ValueError):
                    intake.add_proposals(db, 1, did, [value])
                intake.review(db, 1, did, {"action": "approve"})
                self.assertEqual(
                    intake.add_proposals(db, 1, did, [value], "mock-local"),
                    {"added": 1, "duplicate": 0},
                )
                self.assertEqual(
                    intake.add_proposals(db, 1, did, [value]),
                    {"added": 0, "duplicate": 1},
                )
                with self.assertRaises(ValueError):
                    intake.add_proposals(
                        db, 1, did, [{**value, "evidence": "Invented quote"}]
                    )
                pid = intake.list_proposals(db, 1)[0]["id"]
                with self.assertRaises(ValueError):
                    intake.review_proposal(db, 999, pid, {"action": "approve"})
                intake.review_proposal(
                    db,
                    1,
                    pid,
                    {"action": "approve", "title": "Accessibility discussion"},
                )
                result = intake.list_proposals(db, 1)[0]
                self.assertEqual(result["draft_title"], "Accessibility")
                self.assertEqual(result["title"], "Accessibility discussion")
                self.assertEqual(result["status"], "Approved")
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM events WHERE trip_id=1"
                    ).fetchone()[0],
                    4,
                )
                with self.assertRaises(ValueError):
                    intake.review_proposal(db, 1, pid, {"action": "reject"})

    def test_intake_review_isolation(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(
            app, "DB", Path(temp) / "test.db"
        ):
            app.init()

            def post(path, p):
                body = json.dumps(p).encode()
                result = []
                h = SimpleNamespace(
                    path=path,
                    headers={
                        "Content-Type": "application/json",
                        "Content-Length": str(len(body)),
                    },
                    rfile=io.BytesIO(body),
                    send=lambda code, data: result.append((code, data)),
                )
                app.Handler.do_POST(h)
                return result[0]

            raw = b"Fictional community workshop: accessibility and volunteer training."
            payload = {
                "filename": "sample.txt",
                "content": base64.b64encode(raw).decode(),
                "non_sensitive": True,
            }
            path = "/api/trips/1/documents"
            # No sensitivity attestation is required.
            del payload["non_sensitive"]
            code, r = post(path, payload)
            self.assertEqual(code, 201)
            did = r["id"]
            self.assertEqual(post(path, payload), (200, {"id": did, "duplicate": True}))
            with app.connect() as db:
                self.assertEqual(
                    db.execute(
                        "SELECT original FROM documents WHERE id=?", (did,)
                    ).fetchone()[0],
                    raw,
                )
                self.assertEqual(intake.get_doc(db, 1, did)["status"], "Pending")
                with self.assertRaises(ValueError):
                    intake.get_doc(db, 999, did)
            with patch.object(
                intake,
                "draft",
                return_value=(
                    "Workshop notes",
                    "Read-ahead",
                    "Community participation.",
                    "mock-local",
                ),
            ):
                self.assertEqual(post(f"{path}/{did}/analyze", {})[0], 200)
            self.assertEqual(
                post(
                    f"{path}/{did}/review",
                    {
                        "action": "approve",
                        "title": "Reviewed notes",
                        "category": "Read-ahead",
                        "summary": "Reviewed.",
                    },
                )[0],
                200,
            )
            self.assertEqual(
                post(f"{path}/{did}/review", {"action": "approve"})[0], 400
            )
            with app.connect() as db:
                self.assertEqual(intake.get_doc(db, 1, did)["status"], "Approved")
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM events WHERE trip_id=1"
                    ).fetchone()[0],
                    4,
                )
                self.assertEqual(
                    db.execute("SELECT count(*) FROM documents").fetchone()[0], 1
                )

    def test_email_and_invalid_draft(self):
        text, note = intake.extract(
            "sample.eml",
            b"Subject: Fictional sample\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\nPublic workshop notes.",
        )
        self.assertIn("Public workshop notes", text)
        self.assertIn("Attachments", note)
        with self.assertRaises(ValueError):
            intake.validate_draft(
                {"title": "Example", "category": "Invalid", "summary": ""}
            )


if __name__ == "__main__":
    unittest.main()
