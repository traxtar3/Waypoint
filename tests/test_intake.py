"""Document storage and extraction (model reading is tested in test_trip_ai.py)."""

import base64
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

import app
import intake


def b64(raw):
    return base64.b64encode(raw).decode()


class IntakeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(app, "DB", Path(tmp.name) / "test.db")
        p.start()
        self.addCleanup(p.stop)
        app.init()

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

    def test_extraction_formats_and_validation(self):
        self.assertEqual(intake.extract("a.txt", b"\xef\xbb\xbfhello")[0], "hello")
        eml = b"Subject: Hotel\r\nContent-Type: text/plain\r\n\r\nCheck in at 3pm"
        text, _ = intake.extract("mail.eml", eml)
        self.assertIn("Subject: Hotel", text)
        self.assertIn("Check in at 3pm", text)
        png = b"\x89PNG\r\n\x1a\n" + b"data"
        self.assertEqual(intake.extract("shot.png", png)[0], "")
        for name, raw in (
            ("x.png", b"not a png"),
            ("x.pdf", b"not a pdf"),
            ("x.exe", b"MZ"),
        ):
            with self.assertRaises(ValueError):
                intake.extract(name, raw)
        self.assertEqual(intake.images_for("shot.png", png), [png])
        self.assertEqual(intake.images_for("notes.txt", b"x"), [])

    def test_png_encoder_makes_valid_images(self):
        data = intake._png(2, 1, False, bytes([255, 0, 0, 0, 255, 0]))
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        length, kind = struct.unpack(">I4s", data[8:16])
        self.assertEqual((length, kind), (13, b"IHDR"))
        idat = data.index(b"IDAT")
        size = struct.unpack(">I", data[idat - 4 : idat])[0]
        rows = zlib.decompress(data[idat + 4 : idat + 4 + size])
        self.assertEqual(rows, b"\x00" + bytes([255, 0, 0, 0, 255, 0]))
        self.assertIsNone(intake._png(10, 10, True, b"short"))

    def test_upload_stores_and_queues_documents(self):
        with app.connect() as db:
            base = {"filename": "plans.txt", "content": b64(b"Dinner Friday 7pm")}
            did, dup = intake.upload(db, 1, {**base, "purpose": "plan"})
            doc = intake.get_doc(db, 1, did)
            # "plan" from older clients is now just a trip document.
            self.assertEqual(
                (dup, doc["purpose"], doc["status"], doc["source_integrity"]),
                (False, "trip", "Processing", True),
            )
            self.assertEqual(doc["source_text"], "Dinner Friday 7pm")
            self.assertEqual(intake.upload(db, 1, base), (did, True))
            for bad in (
                {**base, "filename": ""},
                {**base, "filename": "a\x00.txt"},
                {**base, "content": "!!!"},
                {**base, "content": ""},
                {**base, "purpose": "elsewhere"},
                {**base, "purpose": "engagement", "event_id": 999},
            ):
                with self.assertRaises(ValueError):
                    intake.upload(db, 1, bad)
            eid = db.execute("SELECT id FROM events WHERE trip_id=1").fetchone()[0]
            att, _ = intake.upload(
                db,
                1,
                {
                    "filename": "mayor.txt",
                    "content": b64(b"Mayor bio"),
                    "purpose": "engagement",
                    "event_id": eid,
                },
            )
            self.assertEqual(intake.get_doc(db, 1, att)["event_id"], eid)

    def test_remove_and_reupload(self):
        with app.connect() as db:
            p = {"filename": "note.txt", "content": b64(b"Ferry 8:30")}
            did, _ = intake.upload(db, 1, p)
            db.execute(
                "INSERT INTO document_agenda(document_id,trip_id) VALUES(?,1)", (did,)
            )
            intake.document_lifecycle(db, 1, did, "remove")
            self.assertIsNone(
                db.execute("SELECT 1 FROM documents WHERE id=?", (did,)).fetchone()
            )
            self.assertIsNone(
                db.execute(
                    "SELECT 1 FROM document_agenda WHERE document_id=?", (did,)
                ).fetchone()
            )
            again, dup = intake.upload(db, 1, p)
            self.assertFalse(dup)
            self.assertEqual(intake.get_doc(db, 1, again)["status"], "Processing")
            # A soft-deleted copy is brought back and read again.
            db.execute(
                "UPDATE documents SET deleted_at=CURRENT_TIMESTAMP,status='Approved' WHERE id=?",
                (again,),
            )
            self.assertEqual(intake.upload(db, 1, p), (again, False))
            self.assertEqual(intake.get_doc(db, 1, again)["status"], "Processing")

    def test_legacy_pending_documents_become_saved(self):
        with app.connect() as db:
            did, _ = intake.upload(
                db, 1, {"filename": "old.txt", "content": b64(b"Old upload")}
            )
            db.execute("UPDATE documents SET status='Pending' WHERE id=?", (did,))
            db.commit()
        app.init()
        with app.connect() as db:
            self.assertEqual(intake.get_doc(db, 1, did)["status"], "Approved")


if __name__ == "__main__":
    unittest.main()
