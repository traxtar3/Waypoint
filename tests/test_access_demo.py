import io
import json
import tempfile
import unittest
from zipfile import ZipFile
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import app
import access_demo as access


class AccessDemoTest(unittest.TestCase):
    def test_calendar_and_trip_book_follow_trip_access(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                owner, alex = access.login(db, "alex@example.invalid")
                editor, casey = access.login(db, "casey@example.invalid")
                admin, _ = access.login(db, "admin@example.invalid")
                reader, jordan = access.login(db, "jordan@example.invalid")
                outsider, _ = access.login(db, "park@demo.now")
                access.grant(db, 1, alex, casey["email"], "edit", True)
                access.grant(db, 1, alex, jordan["email"], "read")

            def request(path, token, p=None):
                result = []
                body = json.dumps(p).encode() if p is not None else b""
                h = SimpleNamespace(
                    path=path,
                    headers={
                        "Content-Type": "application/json",
                        "Content-Length": str(len(body)),
                        "Cookie": "hoku_session=" + token,
                    },
                    rfile=io.BytesIO(body),
                    send=lambda code, data, *args: result.append((code, data)),
                )
                (app.Handler.do_POST if p is not None else app.Handler.do_GET)(h)
                return result[0]

            path = "/api/personal-calendar"
            trip = [
                {
                    "id": 1,
                    "title": "Community arts conference",
                    "start_date": "2027-02-10",
                    "end_date": "2027-02-12",
                }
            ]
            # Owners and attending travelers see the trip with no opt-in.
            self.assertEqual(request(path, owner), (200, trip))
            self.assertEqual(request(path, editor), (200, trip))
            # Read-only viewers and admins aren't traveling on it.
            self.assertEqual(request(path, reader), (200, []))
            self.assertEqual(request(path, admin), (200, []))
            book = "/api/trips/1/personal-book"
            code, data = request(book, owner)
            self.assertEqual(code, 200)
            self.assertEqual(data["title"], "Community arts conference")
            self.assertEqual(len(data["agenda"]), 4)
            self.assertNotIn("documents", data)
            for token in (editor, reader, admin):
                self.assertEqual(request(book, token)[0], 200)
            self.assertEqual(request(book, outsider)[0], 404)
            word = book + ".docx?sections=cover,agenda"
            code, content = request(word, owner)
            self.assertEqual(code, 200)
            with ZipFile(io.BytesIO(content)) as z:
                self.assertIsNone(z.testzip())
                for part in z.namelist():
                    ET.fromstring(z.read(part))
                document = ET.fromstring(z.read("word/document.xml"))
                ns = {
                    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
                }
                text = " ".join(n.text or "" for n in document.findall(".//w:t", ns))
                self.assertIn("Daily agenda", text)
                self.assertIn("Community arts conference", text)
                self.assertNotIn("Trip overview", text)
                self.assertEqual(len(document.findall(".//w:tbl", ns)), 1)
            self.assertEqual(request(word, reader)[0], 200)
            self.assertEqual(request(word, outsider)[0], 404)
            self.assertEqual(request(book + ".docx?sections=invalid", owner)[0], 400)
            with app.connect() as db:
                trip_row = db.execute("SELECT * FROM trips WHERE id=1").fetchone()
                app.change_trip_lifecycle(db, trip_row, {"action": "delete"})
                db.commit()
            self.assertEqual(request(path, owner), (200, []))
            self.assertEqual(request(book, owner)[0], 404)

    def test_trip_references_are_unique_and_stable(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                initial = db.execute(
                    "SELECT trip_reference FROM trips WHERE id=1"
                ).fetchone()[0]
                for _ in range(30):
                    db.execute(
                        "INSERT INTO trips(title,destination,start_date,end_date,state) VALUES('Sample','Example','2027-02-10','2027-02-12','Planning')"
                    )
                codes = [r[0] for r in db.execute("SELECT trip_reference FROM trips")]
                self.assertEqual(len(codes), len(set(codes)))
                self.assertTrue(
                    all(
                        len(c) == 6 and set(c) <= set(app.REFERENCE_ALPHABET)
                        for c in codes
                    )
                )
                db.execute("UPDATE trips SET title='Updated sample' WHERE id=1")
            app.init()
            with app.connect() as db:
                self.assertEqual(
                    db.execute(
                        "SELECT trip_reference FROM trips WHERE id=1"
                    ).fetchone()[0],
                    initial,
                )

    def test_last_administrator_cannot_be_demoted(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                admin = access.account(db, "admin@example.invalid")
                for action in ("demote", "inactivate", "remove"):
                    with self.assertRaises(ValueError):
                        access.manage_user(
                            db, admin, {"action": action, "email": admin["email"]}
                        )
                db.execute(
                    "INSERT INTO demo_users(email,name,role) VALUES('second-admin@example.invalid','Second Test Administrator','admin')"
                )
                token, _ = access.login(db, "second-admin@example.invalid")
                access.manage_user(
                    db,
                    admin,
                    {"action": "demote", "email": "second-admin@example.invalid"},
                )
                self.assertEqual(
                    access.current(db, {"Cookie": "hoku_session=" + token})["role"],
                    "member",
                )
                self.assertEqual(
                    db.execute(
                        "SELECT COUNT(*) FROM demo_users WHERE active=1 AND role='admin'"
                    ).fetchone()[0],
                    1,
                )
                with self.assertRaises(ValueError):
                    access.manage_user(
                        db, admin, {"action": "demote", "email": admin["email"]}
                    )

    def test_sign_in_survives_restart_and_keeps_acting_for(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                alex = access.account(db, "alex@example.invalid")
                access.set_delegate(
                    db, alex, {"action": "add", "email": "casey@example.invalid"}
                )
                token, _ = access.login(db, "casey@example.invalid")
                headers = {"Cookie": "hoku_session=" + token}
                access.act_as(db, headers, "alex@example.invalid")
                stored = db.execute("SELECT token_hash FROM demo_sessions").fetchall()
                self.assertNotIn(token, [r[0] for r in stored])
            app.init()  # A restart: nothing is held in memory any more.
            with app.connect() as db:
                user = access.current(db, headers)
                self.assertEqual(user["email"], "alex@example.invalid")
                self.assertEqual(user["acting_by"]["email"], "casey@example.invalid")
                self.assertIsNone(access.current(db, {"Cookie": "hoku_session=bad"}))
                db.execute(
                    "UPDATE demo_sessions SET created=datetime('now','-31 days')"
                )
                self.assertIsNone(access.current(db, headers))

    def test_admin_account_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                admin = access.account(db, "admin@example.invalid")
                member = access.account(db, "alex@example.invalid")
                email = "test-new@example.com"
                with self.assertRaises(ValueError):
                    access.manage_user(
                        db,
                        admin,
                        {
                            "action": "add",
                            "email": "not-an-address",
                            "name": "Test Member",
                        },
                    )
                with self.assertRaises(ValueError):
                    access.manage_user(
                        db,
                        member,
                        {"action": "add", "email": email, "name": "Test Member"},
                    )
                access.manage_user(
                    db, admin, {"action": "add", "email": email, "name": "Test Member"}
                )
                token, _ = access.login(db, email)
                access.manage_user(db, admin, {"action": "inactivate", "email": email})
                self.assertIsNone(
                    access.current(db, {"Cookie": "hoku_session=" + token})
                )
                self.assertNotIn(email, [u["email"] for u in access.users(db)])
                access.manage_user(db, admin, {"action": "activate", "email": email})
                access.grant(db, 1, member, email, "edit", False)
                access.manage_user(db, admin, {"action": "remove", "email": email})
                self.assertIsNone(
                    db.execute(
                        "SELECT 1 FROM demo_trip_grants WHERE email=?", (email,)
                    ).fetchone()
                )
                access.manage_user(
                    db, admin, {"action": "remove", "email": member["email"]}
                )
                archived = db.execute(
                    "SELECT deleted_at,purge_after FROM trips WHERE id=1"
                ).fetchone()
                self.assertIsNotNone(archived["deleted_at"])
                self.assertIsNotNone(archived["purge_after"])
                self.assertIsNone(access.owner(db, 1))
                access.manage_user(
                    db, admin, {"action": "remove", "email": "casey@example.invalid"}
                )
                db.commit()
            app.init()
            with app.connect() as db:
                self.assertNotIn(
                    "casey@example.invalid",
                    [u["email"] for u in access.managed_users(db)],
                )

    def test_account_removal_transfers_shared_trip_and_archives_when_due(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                admin = access.account(db, "admin@example.invalid")
                alex = access.account(db, "alex@example.invalid")
                casey = access.account(db, "casey@example.invalid")
                jordan = access.account(db, "jordan@example.invalid")
                access.grant(db, 1, alex, jordan["email"], "edit", True)
                access.grant(db, 1, alex, casey["email"], "edit", True)
                other = db.execute(
                    "INSERT INTO trips(title,destination,start_date,end_date,state) VALUES('Other sample','Example','2027-02-10','2027-02-12','Planning')"
                ).lastrowid
                access.assign(db, other, jordan, jordan["email"])
                access.grant(db, other, jordan, alex["email"], "edit", True)
                access.manage_user(
                    db, admin, {"action": "remove", "email": alex["email"]}
                )
                self.assertEqual(access.owner(db, 1), casey["email"])
                self.assertEqual(access.owner(db, other), jordan["email"])
                self.assertFalse(
                    db.execute(
                        "SELECT 1 FROM demo_trip_grants WHERE email=?", (alex["email"],)
                    ).fetchone()
                )
                self.assertEqual(
                    db.execute(
                        "SELECT auto_archive_after_end FROM trips WHERE id=1"
                    ).fetchone()[0],
                    1,
                )
                db.execute(
                    "UPDATE trips SET end_date=date('now','-29 days') WHERE id=1"
                )
                db.commit()
                self.assertEqual(app.purge_expired_trips(db), 0)
                self.assertIsNone(
                    db.execute("SELECT deleted_at FROM trips WHERE id=1").fetchone()[0]
                )
                db.execute(
                    "UPDATE trips SET end_date=date('now','-30 days') WHERE id=1"
                )
                db.commit()
                self.assertEqual(app.purge_expired_trips(db), 0)
                archived = db.execute(
                    "SELECT deleted_at,purge_after,auto_archive_after_end FROM trips WHERE id=1"
                ).fetchone()
                self.assertIsNotNone(archived["deleted_at"])
                self.assertIsNotNone(archived["purge_after"])
                self.assertEqual(archived["auto_archive_after_end"], 0)
                self.assertIsNone(
                    db.execute(
                        "SELECT deleted_at FROM trips WHERE id=?", (other,)
                    ).fetchone()[0]
                )

    def test_mvp_account_workflow(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "mvp.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                alex, _ = access.login(db, "alex@example.invalid")
                casey, _ = access.login(db, "casey@example.invalid")
                jordan, _ = access.login(db, "jordan@example.invalid")

            def request(path, token=None, payload=None):
                result = []
                body = json.dumps(payload).encode() if payload is not None else b""
                headers = {
                    "Content-Type": "application/json",
                    "Content-Length": str(len(body)),
                }
                if token:
                    headers["Cookie"] = "hoku_session=" + token
                handler = SimpleNamespace(
                    path=path,
                    headers=headers,
                    rfile=io.BytesIO(body),
                    send=lambda code, data, *args, **kwargs: result.append(
                        (code, data)
                    ),
                )
                (app.Handler.do_GET if payload is None else app.Handler.do_POST)(
                    handler
                )
                return result[0]

            self.assertEqual(request("/api/trips")[0], 401)
            code, created = request(
                "/api/trips",
                alex,
                {
                    "title": "Fictional community workshop",
                    "destination": "Sample Town",
                    "start_date": "2027-05-01",
                    "end_date": "2027-05-02",
                },
            )
            self.assertEqual(code, 201)
            path = f"/api/trips/{created['id']}"
            self.assertEqual(request(path, casey)[0], 404)
            self.assertEqual(request(path, jordan)[0], 404)
            self.assertEqual(
                request(
                    path + "/access",
                    alex,
                    {
                        "email": "jordan@example.invalid",
                        "permission": "edit",
                        "attendee": False,
                    },
                )[0],
                200,
            )
            self.assertTrue(request(path, jordan)[1]["can_edit"])
            self.assertEqual(
                request(
                    path + "/access",
                    alex,
                    {
                        "email": "casey@example.invalid",
                        "permission": "read",
                        "attendee": False,
                    },
                )[0],
                200,
            )
            self.assertFalse(request(path, casey)[1]["can_edit"])
            event = {
                "title": "Craft demonstration",
                "kind": "Event",
                "day": "2027-05-01",
                "start": "09:00",
                "end": "10:00",
                "status": "Tentative",
            }
            self.assertEqual(request(path + "/events", casey, event)[0], 403)
            self.assertEqual(request(path + "/events", jordan, event)[0], 201)
            self.assertEqual(request(path, jordan)[1]["unread_changes"], 0)
            detail = request(path, alex)[1]
            self.assertEqual(detail["unread_changes"], 1)
            self.assertTrue(detail["changes"][0]["unreviewed"])
            self.assertEqual(
                request(
                    path + "/acknowledge", alex, {"through": detail["changes"][0]["id"]}
                )[0],
                200,
            )
            self.assertEqual(request(path, alex)[1]["unread_changes"], 0)
            self.assertEqual(
                request(
                    path + "/access",
                    alex,
                    {
                        "email": "casey@example.invalid",
                        "permission": "read",
                        "attendee": True,
                    },
                )[0],
                200,
            )
            self.assertTrue(request(path, casey)[1]["can_edit"])
            self.assertEqual(
                request(
                    path + "/events",
                    casey,
                    {
                        **event,
                        "id": detail["events"][0]["id"],
                        "notes": "Bring fictional craft supplies",
                    },
                )[0],
                201,
            )
            self.assertIn("notes", request(path, alex)[1]["changes"][0]["detail"])
            self.assertEqual(request(path, alex)[1]["unread_changes"], 1)

    def test_explicit_editor_access(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                morgan = access.account(db, "rivera@demo.now")
                kai = access.account(db, "patel@demo.now")
                alex = access.account(db, "alex@example.invalid")
                access.grant(db, 1, alex, morgan["email"], "edit", False)
                self.assertIsNone(access.rights(db, 1, kai))
                self.assertEqual(access.rights(db, 1, morgan), "edit")
                self.assertFalse(access.info(db, 1, morgan)["attendee"])
                self.assertFalse(access.info(db, 1, morgan)["can_manage_access"])
                tid = db.execute(
                    "INSERT INTO trips(title,destination,start_date,end_date,state) VALUES('Demo','Sample','2027-02-10','2027-02-12','Planning')"
                ).lastrowid
                with self.assertRaises(ValueError):
                    access.assign(db, tid, kai, morgan["email"])
                access.assign(db, tid, morgan, morgan["email"])
                self.assertIsNone(access.rights(db, tid, kai))
                access.grant(db, tid, morgan, kai["email"], "edit", False)
                self.assertEqual(access.rights(db, tid, kai), "edit")
                access.grant(db, tid, morgan, kai["email"], "remove")
                self.assertIsNone(access.rights(db, tid, kai))

    def test_changes_only_require_review_by_other_users(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                alex = access.account(db, "alex@example.invalid")
                casey = access.account(db, "casey@example.invalid")
                for user in (alex, casey):
                    access.acknowledge(db, 1, user)
                access.attribute_changes(db, alex)
                first = db.execute(
                    "INSERT INTO changes(trip_id,detail) VALUES(1,'Notes updated')"
                ).lastrowid
                self.assertEqual(access.unread(db, 1, alex), 0)
                self.assertEqual(access.unread(db, 1, casey), 1)
                access.attribute_changes(db, casey)
                second = db.execute(
                    "INSERT INTO changes(trip_id,detail) VALUES(1,'Title updated')"
                ).lastrowid
                self.assertEqual(access.unread(db, 1, alex), 1)
                self.assertEqual(access.unread(db, 1, casey), 1)
                self.assertEqual(
                    db.execute(
                        "SELECT actor_email FROM changes WHERE id=?", (first,)
                    ).fetchone()[0],
                    alex["email"],
                )
                access.acknowledge(db, 1, alex, second)
                self.assertEqual(access.unread(db, 1, alex), 0)
                self.assertEqual(access.unread(db, 1, casey), 1)
                self.assertEqual(
                    app.itinerary.changed_fields(
                        {"title": "Old", "notes": "Old"},
                        {"title": "Old", "notes": "New"},
                    ),
                    ["notes"],
                )

    def test_permanent_delete_requires_deleted_trip_and_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                trip = db.execute("SELECT * FROM trips WHERE id=1").fetchone()
                with self.assertRaises(ValueError):
                    app.change_trip_lifecycle(
                        db, trip, {"action": "purge", "confirmation": "DELETE"}
                    )
                app.change_trip_lifecycle(db, trip, {"action": "delete"})
                trip = db.execute("SELECT * FROM trips WHERE id=1").fetchone()
                with self.assertRaises(ValueError):
                    app.change_trip_lifecycle(
                        db, trip, {"action": "purge", "confirmation": "wrong"}
                    )
                app.change_trip_lifecycle(
                    db, trip, {"action": "purge", "confirmation": "DELETE"}
                )
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM trips").fetchone()[0], 0
                )
                for table in (
                    "events",
                    "documents",
                    "changes",
                    "demo_trip_owners",
                    "demo_trip_grants",
                ):
                    self.assertEqual(
                        db.execute(
                            f"SELECT count(*) FROM {table} WHERE trip_id=1"
                        ).fetchone()[0],
                        0,
                    )

    def test_event_status_and_immediate_delete(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                trip = db.execute("SELECT * FROM trips WHERE id=1").fetchone()
                changes = db.execute(
                    "SELECT COUNT(*) FROM changes WHERE trip_id=1"
                ).fetchone()[0]
                app.itinerary.event_action(
                    db, trip, {"id": 3, "action": "status", "status": "Confirmed"}
                )
                self.assertEqual(
                    db.execute("SELECT status FROM events WHERE id=3").fetchone()[0],
                    "Confirmed",
                )
                self.assertEqual(
                    db.execute(
                        "SELECT COUNT(*) FROM changes WHERE trip_id=1"
                    ).fetchone()[0],
                    changes,
                )
                app.itinerary.event_action(db, trip, {"id": 3, "action": "delete"})
                self.assertIsNone(
                    db.execute("SELECT id FROM events WHERE id=3").fetchone()
                )
                with self.assertRaises(ValueError):
                    app.itinerary.event_action(db, trip, {"id": 3, "action": "restore"})

    def test_acknowledge_only_reviewed_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                user = access.account(db, "alex@example.invalid")
                reviewed = db.execute(
                    "INSERT INTO changes(trip_id,detail) VALUES(1,'Earlier update')"
                ).lastrowid
                newer = db.execute(
                    "INSERT INTO changes(trip_id,detail) VALUES(1,'New fictional update')"
                ).lastrowid
                access.acknowledge(db, 1, user, reviewed)
                self.assertEqual(access.unread(db, 1, user), 1)
                access.acknowledge(db, 1, user, newer)
                self.assertEqual(access.unread(db, 1, user), 0)
                access.acknowledge(db, 1, user, reviewed)
                self.assertEqual(access.unread(db, 1, user), 0)
                with self.assertRaises(ValueError):
                    access.acknowledge(db, 1, user, 999999)

    def test_permissions_and_editors(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                alex = access.account(db, "ALEX@EXAMPLE.INVALID")
                casey = access.account(db, "casey@example.invalid")
                jordan = access.account(db, "jordan@example.invalid")
                admin = access.account(db, "admin@example.invalid")
                self.assertEqual(access.rights(db, 1, alex), "owner")
                self.assertEqual(access.rights(db, 1, casey), "read")
                self.assertIsNone(access.rights(db, 1, jordan))
                self.assertEqual(access.rights(db, 1, admin), "admin")
                self.assertIsNone(access.rights(db, 999, admin))
                self.assertTrue(access.info(db, 1, admin)["can_delete"])
                self.assertTrue(access.info(db, 1, admin)["can_edit"])
                access.grant(db, 1, alex, casey["email"], "read", True)
                self.assertEqual(access.rights(db, 1, casey), "edit")
                with self.assertRaises(ValueError):
                    access.grant(db, 1, casey, jordan["email"], "edit")
                access.grant(db, 1, alex, casey["email"], "remove")
                self.assertIsNone(access.rights(db, 1, casey))
                tid = db.execute(
                    "INSERT INTO trips(title,destination,start_date,end_date,state) VALUES('Demo','Sample','2027-02-10','2027-02-12','Planning')"
                ).lastrowid
                with self.assertRaises(ValueError):
                    access.assign(db, tid, casey, alex["email"])
                access.assign(db, tid, alex, alex["email"])
                access.grant(db, tid, alex, jordan["email"], "edit")
                self.assertEqual(access.owner(db, tid), alex["email"])
                self.assertEqual(access.rights(db, tid, jordan), "edit")
                db.execute(
                    "INSERT INTO changes(trip_id,detail) VALUES(?, 'Fictional update')",
                    (tid,),
                )
                self.assertEqual(access.unread(db, tid, alex), 1)
                access.acknowledge(db, tid, alex)
                self.assertEqual(access.unread(db, tid, alex), 0)
                self.assertEqual(access.unread(db, tid, jordan), 1)

    def test_server_checks_and_trip_edit(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                a, _ = access.login(db, "alex@example.invalid")
                c, _ = access.login(db, "casey@example.invalid")
                j, _ = access.login(db, "jordan@example.invalid")

            def post(path, p, token):
                body = json.dumps(p).encode()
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

            path = "/api/trips/1/edit"
            p = {
                "title": "Revised fictional title",
                "state": "Planning",
                "start_date": "2027-02-09",
                "end_date": "2027-02-13",
                "destinations": [],
                "destination": "Sample City",
            }
            self.assertEqual(post(path, p, "invalid")[0], 401)
            self.assertEqual(post(path, p, c)[0], 403)
            self.assertEqual(post(path, p, j)[0], 404)
            self.assertEqual(post(path, {**p, "start_date": "2027-02-11"}, a)[0], 400)
            self.assertEqual(post(path, p, a)[0], 200)
            with app.connect() as db:
                t = db.execute("SELECT * FROM trips WHERE id=1").fetchone()
                self.assertEqual(t["title"], p["title"])
                self.assertEqual(t["end_date"], p["end_date"])

    def test_admin_has_full_access_to_other_owners_trip(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                admin, _ = access.login(db, "admin@example.invalid")
                owner, _ = access.login(db, "alex@example.invalid")
                viewer, _ = access.login(db, "casey@example.invalid")
                before = db.execute(
                    "SELECT count(*) FROM events WHERE trip_id=1"
                ).fetchone()[0]

            def post(suffix, p, token):
                body = json.dumps(p).encode()
                result = []
                h = SimpleNamespace(
                    path="/api/trips/1/" + suffix,
                    headers={
                        "Content-Type": "application/json",
                        "Content-Length": str(len(body)),
                        "Cookie": "hoku_session=" + token,
                    },
                    rfile=io.BytesIO(body),
                    send=lambda code, data: result.append((code, data)),
                )
                app.Handler.do_POST(h)
                return result[0][0]

            def get(path, token):
                result = []
                h = SimpleNamespace(
                    path=path,
                    headers={"Cookie": "hoku_session=" + token},
                    send=lambda code, data, *args: result.append((code, data)),
                )
                app.Handler.do_GET(h)
                return result[0]

            trips = get("/api/trips", admin)[1]
            self.assertEqual([t["id"] for t in trips], [1])
            self.assertEqual(trips[0]["access"], "admin")
            self.assertTrue(trips[0]["can_edit"] and trips[0]["can_manage_access"])
            self.assertFalse(trips[0]["shared_with_me"])
            self.assertEqual(get("/api/admin/trips", admin)[0], 404)
            code, detail = get("/api/trips/1", admin)
            self.assertEqual(code, 200)
            self.assertEqual(len(detail["events"]), before)
            self.assertEqual(get("/api/trips/1/documents/1/source", admin)[0], 200)
            with patch(
                "ai.chat", return_value=('{"answer": "Yes.", "sources": []}', "m")
            ):
                self.assertEqual(
                    post("assistant", {"question": "Anything?"}, admin), 200
                )
            self.assertEqual(
                post(
                    "access",
                    {"email": "casey@example.invalid", "permission": "edit"},
                    admin,
                ),
                200,
            )
            self.assertEqual(
                post("lifecycle", {"action": "status", "state": "Ready"}, admin),
                200,
            )
            # Read-only members still can't delete.
            self.assertEqual(
                post(
                    "access",
                    {"email": "casey@example.invalid", "permission": "read"},
                    admin,
                ),
                200,
            )
            self.assertEqual(post("lifecycle", {"action": "delete"}, viewer), 403)
            self.assertEqual(post("lifecycle", {"action": "delete"}, admin), 200)
            with app.connect() as db:
                self.assertTrue(
                    db.execute("SELECT deleted_at FROM trips WHERE id=1").fetchone()[0]
                )
            self.assertEqual(post("lifecycle", {"action": "restore"}, admin), 200)
            self.assertEqual(post("lifecycle", {"action": "delete"}, owner), 200)
            self.assertEqual(
                post("lifecycle", {"action": "purge", "confirmation": "DELETE"}, admin),
                200,
            )
            with app.connect() as db:
                self.assertIsNone(
                    db.execute("SELECT 1 FROM trips WHERE id=1").fetchone()
                )

    def test_admin_promotion_grants_full_trip_access(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                admin, _ = access.login(db, "admin@example.invalid")
                member, _ = access.login(db, "jordan@example.invalid")

            def post(token, action, email):
                payload = json.dumps({"action": action, "email": email}).encode()
                result = []
                h = SimpleNamespace(
                    path="/api/admin/users",
                    headers={
                        "Content-Type": "application/json",
                        "Content-Length": str(len(payload)),
                        "Cookie": "hoku_session=" + token,
                    },
                    rfile=io.BytesIO(payload),
                    send=lambda code, data: result.append((code, data)),
                )
                app.Handler.do_POST(h)
                return result[0][0]

            self.assertEqual(post(member, "promote", "jordan@example.invalid"), 403)
            self.assertEqual(post(admin, "promote", "jordan@example.invalid"), 200)
            with app.connect() as db:
                promoted = access.account(db, "jordan@example.invalid")
                self.assertEqual(promoted["role"], "admin")
                self.assertEqual(access.rights(db, 1, promoted), "admin")
            self.assertEqual(post(admin, "demote", "jordan@example.invalid"), 200)
            self.assertEqual(post(admin, "demote", "admin@example.invalid"), 400)

    def test_trip_retention_deadline_and_expiry(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                trip = db.execute("SELECT * FROM trips WHERE id=1").fetchone()
                app.change_trip_lifecycle(db, trip, {"action": "delete"})
                row = db.execute(
                    "SELECT *,julianday(purge_after)-julianday(deleted_at) AS days FROM trips WHERE id=1"
                ).fetchone()
                self.assertEqual(row["days"], 180)
                db.commit()
                self.assertEqual(app.purge_expired_trips(db), 0)
                app.change_trip_lifecycle(db, row, {"action": "restore"})
                restored = db.execute("SELECT * FROM trips WHERE id=1").fetchone()
                self.assertIsNone(restored["purge_after"])
                app.change_trip_lifecycle(db, restored, {"action": "delete"})
                db.execute(
                    "UPDATE trips SET purge_after=datetime('now','-1 second') WHERE id=1"
                )
                db.commit()
                self.assertEqual(app.purge_expired_trips(db), 1)
                self.assertIsNone(
                    db.execute("SELECT id FROM trips WHERE id=1").fetchone()
                )
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM events WHERE trip_id=1"
                    ).fetchone()[0],
                    0,
                )

    def test_existing_retention_removes_only_deleted_items(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "access.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                db.execute("UPDATE events SET deleted_at=CURRENT_TIMESTAMP WHERE id=3")
                db.execute(
                    "UPDATE documents SET deleted_at=CURRENT_TIMESTAMP WHERE id=(SELECT MIN(id) FROM documents)"
                )
                active = db.execute(
                    "SELECT count(*) FROM events WHERE deleted_at IS NULL"
                ).fetchone()[0]
                db.commit()
                self.assertEqual(
                    app.apply_existing_retention(db),
                    {"documents": 1, "agenda_items": 1, "skipped": 0, "trips": 0},
                )
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM events WHERE deleted_at IS NULL"
                    ).fetchone()[0],
                    active,
                )
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM documents WHERE deleted_at IS NOT NULL"
                    ).fetchone()[0],
                    0,
                )

    def test_delegate_acts_for_principal(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "delegation.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                db.execute(
                    "UPDATE demo_users SET role='admin' WHERE email='alex@example.invalid'"
                )
                db.commit()
                alex, _ = access.login(db, "alex@example.invalid")
                sec, _ = access.login(db, "park@demo.now")

            def call(path, token, p=None):
                result = []
                body = json.dumps(p).encode() if p is not None else b""
                h = SimpleNamespace(
                    path=path,
                    headers={
                        "Content-Type": "application/json",
                        "Content-Length": str(len(body)),
                        "Cookie": "hoku_session=" + token,
                    },
                    rfile=io.BytesIO(body),
                    send=lambda code, data, *a, **k: result.append((code, data)),
                )
                (app.Handler.do_POST if p is not None else app.Handler.do_GET)(h)
                return result[0]

            # Without a delegation, acting for someone is refused.
            act = {"email": "alex@example.invalid"}
            self.assertEqual(call("/api/account/act-as", sec, act)[0], 400)
            self.assertEqual(call("/api/trips/1", sec)[0], 404)
            for bad in (
                {"action": "add", "email": "alex@example.invalid"},
                {"action": "add", "email": "nobody@x.invalid"},
                {"action": "fly", "email": "park@demo.now"},
            ):
                self.assertEqual(call("/api/account/delegates", alex, bad)[0], 400)
            code, data = call(
                "/api/account/delegates",
                alex,
                {"action": "add", "email": "PARK@demo.now"},
            )
            self.assertEqual([d["email"] for d in data["delegates"]], ["park@demo.now"])
            code, s = call("/api/session", sec)
            self.assertEqual(
                [u["email"] for u in s["can_act_for"]], ["alex@example.invalid"]
            )
            self.assertEqual(call("/api/account/act-as", sec, act)[0], 200)
            code, s = call("/api/session", sec)
            self.assertEqual(s["user"]["email"], "alex@example.invalid")
            self.assertEqual(s["user"]["acting_by"]["email"], "park@demo.now")
            self.assertEqual(
                s["user"]["role"], "member"
            )  # Admin powers stay with Alex.
            self.assertEqual(call("/api/admin/ai", sec)[0], 403)
            # The delegate works on Alex's trip as Alex.
            code, t = call("/api/trips/1", sec)
            self.assertEqual((code, t["access"]), (200, "owner"))
            code, _ = call(
                "/api/trips/1/edit",
                sec,
                {
                    **{
                        k: t[k]
                        for k in ("title", "destination", "start_date", "end_date")
                    },
                    "description": "Updated by the secretary",
                },
            )
            self.assertEqual(code, 200)
            with app.connect() as db:
                change = db.execute(
                    "SELECT actor_email,actor_delegate FROM changes ORDER BY id DESC LIMIT 1"
                ).fetchone()
            self.assertEqual(tuple(change), ("alex@example.invalid", "park@demo.now"))
            # Alex sees the secretary's change as new; the secretary doesn't.
            self.assertGreater(call("/api/trips/1", alex)[1]["unread_changes"], 0)
            self.assertEqual(call("/api/trips/1", sec)[1]["unread_changes"], 0)
            # Revoking ends acting immediately.
            call(
                "/api/account/delegates",
                alex,
                {"action": "remove", "email": "park@demo.now"},
            )
            code, s = call("/api/session", sec)
            self.assertEqual(s["user"]["email"], "park@demo.now")
            self.assertEqual(call("/api/trips/1", sec)[0], 404)


if __name__ == "__main__":
    unittest.main()
