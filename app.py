"""Waypoint local-only prototype. No external services or TARS dependencies."""

import json
import os
import re
import sqlite3
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import itinerary
import intake
import fixture_agenda
import access_demo
import demo_reference
import location_reference
import book_export
import importlib.util

ROOT = Path(__file__).resolve().parent
ACCESS_DEMO = (
    os.environ.get("WAYPOINT_ACCESS_DEMO", "1" if __name__ == "__main__" else "0")
    == "1"
)
DB = (
    ROOT / "instance" / "access-demo.db"
    if ACCESS_DEMO
    else Path(os.environ.get("WAYPOINT_DB", ROOT / "instance" / "waypoint.db"))
)
STATIC = ROOT / "static"
TYPES = {
    "Flight",
    "Lodging",
    "Meeting",
    "Transit",
    "Meal",
    "Personal",
    "Other",
    "Tour",
    "Restaurant",
    "Car rental",
    "Event",
    "Transportation",
}
STATES = {"Proposed", "Planning", "Ready", "In progress", "Complete", "Cancelled"}
REFERENCE_ALPHABET = "ACDEFHJKMNPQRTUVWXY3479"


def migrate_trip_references(db):
    if "trip_reference" not in {
        r["name"] for r in db.execute("PRAGMA table_info(trips)")
    }:
        db.execute(
            "ALTER TABLE trips ADD COLUMN trip_reference TEXT NOT NULL DEFAULT ''"
        )
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS trip_reference_unique ON trips(trip_reference) WHERE trip_reference<>''"
    )
    # Each candidate is independent of itinerary content. Retry if already assigned.
    char = f"substr('{REFERENCE_ALPHABET}',1+((random() & 2147483647)%{len(REFERENCE_ALPHABET)}),1)"
    candidate = "||".join([char] * 6)
    select = f"""(WITH RECURSIVE candidates(code) AS (
        SELECT {candidate} UNION ALL SELECT {candidate} FROM candidates
        WHERE EXISTS(SELECT 1 FROM trips WHERE trip_reference=code)
        ) SELECT code FROM candidates WHERE NOT EXISTS(SELECT 1 FROM trips WHERE trip_reference=code) LIMIT 1)"""
    for row in db.execute("SELECT id FROM trips WHERE trip_reference='' ").fetchall():
        db.execute(f"UPDATE trips SET trip_reference={select} WHERE id=?", (row["id"],))
    db.execute(
        f"""CREATE TRIGGER IF NOT EXISTS assign_trip_reference AFTER INSERT ON trips
        WHEN NEW.trip_reference='' BEGIN UPDATE trips SET trip_reference={select} WHERE id=NEW.id; END"""
    )


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def init():
    with connect() as db:
        db.executescript(
            """CREATE TABLE IF NOT EXISTS trips(
          id INTEGER PRIMARY KEY, title TEXT NOT NULL, destination TEXT NOT NULL,
          start_date TEXT NOT NULL, end_date TEXT NOT NULL, state TEXT NOT NULL,
          description TEXT NOT NULL DEFAULT '', deleted_at TEXT);
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, trip_id INTEGER NOT NULL REFERENCES trips(id),
          title TEXT NOT NULL, kind TEXT NOT NULL, day TEXT NOT NULL, start TEXT NOT NULL,
          end TEXT NOT NULL, location TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
          status TEXT NOT NULL DEFAULT 'Tentative', confirmation_number TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS changes(id INTEGER PRIMARY KEY, trip_id INTEGER NOT NULL REFERENCES trips(id),
          detail TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS travelers(id INTEGER PRIMARY KEY, trip_id INTEGER NOT NULL REFERENCES trips(id), name TEXT NOT NULL, role TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);"""
        )
        if "deleted_at" not in {
            r["name"] for r in db.execute("PRAGMA table_info(trips)")
        }:
            db.execute("ALTER TABLE trips ADD COLUMN deleted_at TEXT")
        if "purge_after" not in {
            r["name"] for r in db.execute("PRAGMA table_info(trips)")
        }:
            db.execute("ALTER TABLE trips ADD COLUMN purge_after TEXT")
        if "auto_archive_after_end" not in {
            r["name"] for r in db.execute("PRAGMA table_info(trips)")
        }:
            db.execute(
                "ALTER TABLE trips ADD COLUMN auto_archive_after_end INTEGER NOT NULL DEFAULT 0"
            )
        if "personal_civilian_calendar" not in {
            r["name"] for r in db.execute("PRAGMA table_info(trips)")
        }:
            db.execute(
                "ALTER TABLE trips ADD COLUMN personal_civilian_calendar INTEGER NOT NULL DEFAULT 0"
            )
        migrate_trip_references(db)
        db.execute(
            "UPDATE trips SET purge_after=datetime(deleted_at,'+180 days') WHERE deleted_at IS NOT NULL AND purge_after IS NULL"
        )
        if "actor_email" not in {
            r["name"] for r in db.execute("PRAGMA table_info(changes)")
        }:
            db.execute("ALTER TABLE changes ADD COLUMN actor_email TEXT")
        if "confirmation_number" not in {
            r["name"] for r in db.execute("PRAGMA table_info(events)")
        }:
            db.execute(
                "ALTER TABLE events ADD COLUMN confirmation_number TEXT NOT NULL DEFAULT ''"
            )
        itinerary.migrate(db)
        intake.migrate(db)
        fixture_agenda.migrate(db)
        db.execute("UPDATE trips SET state='Planning' WHERE state='Approved'")
        if ACCESS_DEMO:
            access_demo.migrate(db)
        # Migrate only the explicitly fictional benchmark placeholders, never infer real identifiers.
        fixture = db.execute(
            "SELECT value FROM settings WHERE key='fictional_book_benchmark_v1'"
        ).fetchone()
        if (
            fixture
            and not db.execute(
                "SELECT 1 FROM settings WHERE key='confirmation_migration_v1'"
            ).fetchone()
        ):
            for row in db.execute(
                "SELECT id,notes FROM events WHERE trip_id=? AND confirmation_number=''",
                (fixture[0],),
            ).fetchall():
                match = re.fullmatch(
                    r"Reservation: (DEMO-[A-Z0-9]+)(?:; (.*))?", row["notes"]
                )
                if match:
                    db.execute(
                        "UPDATE events SET confirmation_number=?,notes=? WHERE id=?",
                        (match[1], match[2] or "", row["id"]),
                    )
            db.execute("INSERT INTO settings VALUES('confirmation_migration_v1','1')")
        if not db.execute("SELECT 1 FROM settings WHERE key='initialized'").fetchone():
            tid = db.execute(
                "INSERT INTO trips(title,destination,start_date,end_date,state,description) VALUES(?,?,?,?,?,?)",
                (
                    "Community arts conference",
                    "Sample City",
                    "2027-02-10",
                    "2027-02-12",
                    "Planning",
                    "Fictional demonstration • review community arts initiatives",
                ),
            ).lastrowid
            db.executemany(
                "INSERT INTO events(trip_id,title,kind,day,start,end,location,notes,status) VALUES(?,?,?,?,?,?,?,?,?)",
                [
                    (
                        tid,
                        "Hotel check-in",
                        "Lodging",
                        "2027-02-10",
                        "15:00",
                        "15:30",
                        "Example Hotel",
                        "",
                        "Confirmed",
                    ),
                    (
                        tid,
                        "Conference opening",
                        "Meeting",
                        "2027-02-11",
                        "09:00",
                        "10:00",
                        "Example Conference Center",
                        "Review the program before arrival.",
                        "Confirmed",
                    ),
                    (
                        tid,
                        "Working lunch",
                        "Meal",
                        "2027-02-11",
                        "12:00",
                        "13:00",
                        "Conference Center",
                        "",
                        "Tentative",
                    ),
                    (
                        tid,
                        "Hotel check-out",
                        "Lodging",
                        "2027-02-12",
                        "08:00",
                        "08:30",
                        "Example Hotel",
                        "",
                        "Confirmed",
                    ),
                ],
            )
            db.executemany(
                "INSERT INTO travelers(trip_id,name,role) VALUES(?,?,?)",
                [(tid, "Alex Morgan", "Traveler"), (tid, "Casey Lee", "Coordinator")],
            )
            db.execute("INSERT INTO settings VALUES('initialized','1')")
            if ACCESS_DEMO:
                db.execute(
                    "INSERT INTO demo_trip_owners VALUES(?,'alex@example.invalid')",
                    (tid,),
                )
                db.execute(
                    "INSERT INTO demo_trip_grants VALUES(?,'casey@example.invalid','read',0)",
                    (tid,),
                )
                demo_reference.seed(db, tid)
        if ACCESS_DEMO:
            demo_reference.seed_event_bio(db)


def clean(value, limit=500):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("Invalid text field")
    return value.strip()


def date(value):
    return datetime.strptime(value, "%Y-%m-%d").date().isoformat()


def clock(value):
    return datetime.strptime(value, "%H:%M").strftime("%H:%M")


def edit_trip(db, trip, p):
    tid = trip["id"]
    title = clean(p["title"])
    begin, end = date(p["start_date"]), date(p["end_date"])
    state = p.get("state", trip["state"])
    if not title or end < begin or state not in STATES:
        raise ValueError("Invalid trip dates, title or status")
    outside = db.execute(
        "SELECT COUNT(*) FROM events WHERE trip_id=? AND deleted_at IS NULL AND (day<? OR day>? OR COALESCE(NULLIF(end_day,''),day)<? OR COALESCE(NULLIF(end_day,''),day)>?)",
        (tid, begin, end, begin, end),
    ).fetchone()[0]
    if outside:
        raise ValueError(
            f"{outside} agenda item(s) would fall outside the revised trip dates. Adjust them before shortening the trip."
        )
    if db.execute(
        "SELECT 1 FROM hotel_stays WHERE trip_id=? AND deleted_at IS NULL AND (checkin_day<? OR checkout_day>?)",
        (tid, begin, end),
    ).fetchone():
        raise ValueError("A hotel stay would fall outside the revised trip dates.")
    destinations = p.get("destinations")
    if destinations is not None:
        if not isinstance(destinations, list) or len(destinations) > 30:
            raise ValueError("Invalid destinations")
        wanted = [itinerary.destination_data(d) for d in destinations]
        if len(set(wanted)) != len(wanted):
            raise ValueError("Duplicate destinations")
        old = db.execute(
            "SELECT * FROM destinations WHERE trip_id=?", (tid,)
        ).fetchall()
        for row in old:
            if (row["name"], row["zone"]) not in wanted:
                if (
                    db.execute(
                        "SELECT 1 FROM events WHERE trip_id=? AND (origin_id=? OR destination_id=?)",
                        (tid, row["id"], row["id"]),
                    ).fetchone()
                    or db.execute(
                        "SELECT 1 FROM hotel_stays WHERE trip_id=? AND destination_id=?",
                        (tid, row["id"]),
                    ).fetchone()
                ):
                    raise ValueError(
                        "A city is used by an agenda item or hotel; retain it until those items are changed."
                    )
                db.execute("DELETE FROM destinations WHERE id=?", (row["id"],))
        for position, (name, zone) in enumerate(wanted, 1):
            did = itinerary.add_destination(db, tid, {"name": name, "zone": zone})
            db.execute("UPDATE destinations SET position=? WHERE id=?", (position, did))
        destination = itinerary.summary_destinations(db, tid) or clean(
            p.get("destination", trip["destination"])
        )
    else:
        destination = clean(p.get("destination", trip["destination"]))
    if not destination:
        raise ValueError("Destination required")
    description = clean(p.get("description", trip["description"]), 2000)
    db.execute(
        "UPDATE trips SET title=?,destination=?,start_date=?,end_date=?,state=?,description=? WHERE id=?",
        (title, destination, begin, end, state, description, tid),
    )
    fields = itinerary.changed_fields(
        trip,
        dict(
            title=title,
            destination=destination,
            start_date=begin,
            end_date=end,
            state=state,
            description=description,
        ),
    )
    if fields:
        db.execute(
            "INSERT INTO changes(trip_id,detail) VALUES(?,?)",
            (tid, "Trip details updated: " + ", ".join(fields)),
        )


def change_trip_lifecycle(db, trip, payload):
    action = payload.get("action")
    tid = trip["id"]
    if action == "status":
        state = payload.get("state")
        if not isinstance(state, str) or state not in STATES:
            raise ValueError("Invalid trip status")
        if trip["deleted_at"]:
            raise ValueError("Restore the trip before editing its status")
        if state == trip["state"]:
            return
        db.execute("UPDATE trips SET state=? WHERE id=?", (state, tid))
        detail = f"Status: {trip['state']} → {state}"
    elif action == "delete":
        if trip["deleted_at"]:
            return
        db.execute(
            "UPDATE trips SET deleted_at=CURRENT_TIMESTAMP,purge_after=datetime('now','+180 days') WHERE id=?",
            (tid,),
        )
        detail = "Trip moved to deleted trips"
    elif action == "restore":
        if not trip["deleted_at"]:
            return
        db.execute(
            "UPDATE trips SET deleted_at=NULL,purge_after=NULL WHERE id=?", (tid,)
        )
        detail = "Trip restored"
    elif action == "purge":
        if not trip["deleted_at"] or payload.get("confirmation") != "DELETE":
            raise ValueError(
                "Only a deleted trip can be permanently deleted; enter DELETE to confirm."
            )
        if ACCESS_DEMO:
            for table in (
                "demo_acknowledgments",
                "demo_trip_grants",
                "demo_trip_owners",
            ):
                db.execute(f"DELETE FROM {table} WHERE trip_id=?", (tid,))
        db.execute(
            "DELETE FROM fixture_agenda_imports WHERE document_id IN (SELECT id FROM documents WHERE trip_id=?) OR event_id IN (SELECT id FROM events WHERE trip_id=?)",
            (tid, tid),
        )
        for table in (
            "preparation_proposals",
            "documents",
            "events",
            "hotel_stays",
            "destinations",
            "travelers",
            "changes",
        ):
            db.execute(f"DELETE FROM {table} WHERE trip_id=?", (tid,))
        db.execute("DELETE FROM trips WHERE id=?", (tid,))
        return
    else:
        raise ValueError("Invalid trip action")
    db.execute("INSERT INTO changes(trip_id,detail) VALUES(?,?)", (tid, detail))


def purge_expired_trips(db):
    """Archive transferred trips when due, then purge expired archives."""
    db.execute("BEGIN IMMEDIATE")
    due = db.execute(
        "SELECT * FROM trips WHERE auto_archive_after_end=1 AND deleted_at IS NULL AND date(end_date,'+30 days')<=date('now')"
    ).fetchall()
    for trip in due:
        change_trip_lifecycle(db, trip, {"action": "delete"})
        db.execute(
            "UPDATE trips SET auto_archive_after_end=0 WHERE id=?", (trip["id"],)
        )
    expired = db.execute(
        "SELECT * FROM trips WHERE deleted_at IS NOT NULL AND purge_after IS NOT NULL AND purge_after<=CURRENT_TIMESTAMP"
    ).fetchall()
    for trip in expired:
        change_trip_lifecycle(db, trip, {"action": "purge", "confirmation": "DELETE"})
    db.commit()
    return len(expired)


def apply_existing_retention(db):
    """Explicitly requested one-time cleanup of already deleted records only."""
    db.execute("BEGIN IMMEDIATE")
    if "purge_after" not in {r["name"] for r in db.execute("PRAGMA table_info(trips)")}:
        db.execute("ALTER TABLE trips ADD COLUMN purge_after TEXT")
    db.execute(
        "UPDATE trips SET purge_after=datetime(deleted_at,'+180 days') WHERE deleted_at IS NOT NULL"
    )
    documents = db.execute(
        "SELECT id,trip_id FROM documents WHERE deleted_at IS NOT NULL"
    ).fetchall()
    for doc in documents:
        intake.document_lifecycle(db, doc["trip_id"], doc["id"], "remove")
    deleted = db.execute(
        "SELECT * FROM events WHERE deleted_at IS NOT NULL ORDER BY id"
    ).fetchall()
    removed = 0
    skipped = 0
    for event in deleted:
        if not db.execute(
            "SELECT 1 FROM events WHERE id=? AND deleted_at IS NOT NULL", (event["id"],)
        ).fetchone():
            continue
        if event["reservation_id"] and (
            db.execute(
                "SELECT 1 FROM events WHERE trip_id=? AND reservation_id=? AND deleted_at IS NULL",
                (event["trip_id"], event["reservation_id"]),
            ).fetchone()
            or db.execute(
                "SELECT 1 FROM hotel_stays WHERE id=? AND trip_id=? AND deleted_at IS NULL",
                (event["reservation_id"], event["trip_id"]),
            ).fetchone()
        ):
            skipped += 1
            continue
        count = db.execute(
            "SELECT count(*) FROM events WHERE trip_id=? AND "
            + ("reservation_id=?" if event["reservation_id"] else "id=?"),
            (event["trip_id"], event["reservation_id"] or event["id"]),
        ).fetchone()[0]
        trip = db.execute(
            "SELECT * FROM trips WHERE id=?", (event["trip_id"],)
        ).fetchone()
        itinerary.event_action(db, trip, {"id": event["id"], "action": "delete"})
        removed += count
    db.commit()
    return {
        "documents": len(documents),
        "agenda_items": removed,
        "skipped": skipped,
        "trips": purge_expired_trips(db),
    }


class RetentionServer(ThreadingHTTPServer):
    next_retention_check = 0

    def service_actions(self):
        now = time.monotonic()
        if now < self.next_retention_check:
            return
        self.next_retention_check = now + 60
        try:
            with connect() as db:
                purge_expired_trips(db)
        except sqlite3.Error:
            print("Retention maintenance failed; will retry.", flush=True)


class Handler(BaseHTTPRequestHandler):
    def send(
        self, code, content, kind="application/json", disposition=None, cookie=None
    ):
        body = json.dumps(content).encode() if kind == "application/json" else content
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if disposition:
            self.send_header("Content-Disposition", disposition)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/health":
            return self.send(
                200,
                {
                    "status": "ok",
                    "mode": "local-demo",
                    "features": [
                        "confirmation_number",
                        "trip_lifecycle",
                        "multi_destination",
                        "document_intake",
                        "preparation_proposals",
                        "document_lifecycle",
                    ],
                    "pdf_text_extraction": importlib.util.find_spec("pypdf")
                    is not None,
                },
            )
        if path == "/api/zones":
            return self.send(200, itinerary.zones())
        if path == "/api/session":
            if not ACCESS_DEMO:
                return self.send(200, {"demo": False})
            with connect() as db:
                user = access_demo.current(db, self.headers)
                return self.send(
                    200,
                    {
                        "demo": True,
                        "user": user,
                        "users": access_demo.users(db),
                        **(
                            {"managed_users": access_demo.managed_users(db)}
                            if user and user["role"] == "admin"
                            else {}
                        ),
                    },
                )
        if path == "/api/trips":
            with connect() as db:
                rows = [
                    dict(r)
                    for r in db.execute("SELECT * FROM trips ORDER BY start_date")
                ]
                if ACCESS_DEMO:
                    user = access_demo.current(db, self.headers)
                    if not user:
                        return self.send(
                            401, {"error": "Select a fictional demo account"}
                        )
                    rows = [
                        {**r, **access_demo.info(db, r["id"], user)}
                        for r in rows
                        if access_demo.rights(db, r["id"], user)
                    ]
                return self.send(200, rows)
        if path == "/api/admin/trips" and ACCESS_DEMO:
            with connect() as db:
                user = access_demo.current(db, self.headers)
                if not user or user["role"] != "admin":
                    return self.send(403, {"error": "Administrator required"})
                return self.send(
                    200,
                    [
                        dict(r)
                        for r in db.execute(
                            "SELECT t.id, t.trip_reference, o.email AS owner_email, t.deleted_at IS NOT NULL AS deleted FROM trips t LEFT JOIN demo_trip_owners o ON t.id=o.trip_id WHERE o.trip_id IS NOT NULL OR t.deleted_at IS NOT NULL ORDER BY t.id"
                        )
                    ],
                )
        if path == "/api/personal-calendar" and ACCESS_DEMO:
            with connect() as db:
                user = access_demo.current(db, self.headers)
                if not user:
                    return self.send(401, {"error": "Select a profile"})
                return self.send(
                    200,
                    [
                        dict(r)
                        for r in db.execute(
                            """SELECT t.id,t.title,t.start_date,t.end_date
                    FROM trips t JOIN demo_trip_owners o ON o.trip_id=t.id
                    WHERE o.email=? AND t.personal_civilian_calendar=1 AND t.deleted_at IS NULL AND t.state<>'Cancelled'
                    ORDER BY t.start_date,t.id""",
                            (user["email"],),
                        )
                    ],
                )
        book_route = re.fullmatch(r"/api/trips/(\d+)/personal-book(\.docx)?", path)
        if book_route and ACCESS_DEMO:
            with connect() as db:
                user = access_demo.current(db, self.headers)
                if not user:
                    return self.send(401, {"error": "Select a profile"})
                tid = int(book_route[1])
                record = db.execute(
                    """SELECT t.id,t.trip_reference,t.title,t.destination,t.start_date,t.end_date,t.description
                    FROM trips t JOIN demo_trip_owners o ON o.trip_id=t.id
                    WHERE t.id=? AND o.email=? AND t.personal_civilian_calendar=1 AND t.deleted_at IS NULL""",
                    (tid, user["email"]),
                ).fetchone()
                if not record:
                    return self.send(
                        404, {"error": "Trip book is unavailable for this record"}
                    )
                agenda = [
                    dict(r)
                    for r in db.execute(
                        """SELECT day,start,end,COALESCE(NULLIF(end_day,''),day) AS end_day,title,kind,location,notes,status
                    FROM events WHERE trip_id=? AND deleted_at IS NULL ORDER BY day,start,id""",
                        (tid,),
                    )
                ]
                book = {**dict(record), "agenda": agenda}
                if book_route[2]:
                    selected = (
                        parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                        .get(
                            "sections", [",".join(k for k, _ in book_export.SECTIONS)]
                        )[0]
                        .split(",")
                    )
                    try:
                        content = book_export.word_book(book, selected)
                    except ValueError as e:
                        return self.send(400, {"error": str(e)})
                    return self.send(
                        200,
                        content,
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        f'attachment; filename="waypoint-trip-book-{record["trip_reference"]}.docx"',
                    )
                return self.send(200, book)
        parts = path.strip("/").split("/")
        if (
            len(parts) in (5, 6)
            and parts[:2] == ["api", "trips"]
            and parts[2].isdigit()
            and parts[3] == "documents"
            and parts[4].isdigit()
        ):
            with connect() as db:
                tid, did = int(parts[2]), int(parts[4])
                trip = db.execute(
                    "SELECT deleted_at FROM trips WHERE id=?", (tid,)
                ).fetchone()
                if ACCESS_DEMO and not access_demo.rights(
                    db, tid, access_demo.current(db, self.headers)
                ):
                    return self.send(404, {"error": "Trip not found"})
                if not trip or trip["deleted_at"]:
                    return self.send(404, {"error": "Trip not found"})
                if len(parts) == 6 and parts[5] in {"source", "view"}:
                    row = db.execute(
                        "SELECT filename,original FROM documents WHERE trip_id=? AND id=? AND deleted_at IS NULL",
                        (tid, did),
                    ).fetchone()
                    if not row:
                        return self.send(404, {"error": "Document not found"})
                    ext = Path(row["filename"]).suffix.lower()
                    mime = {
                        ".pdf": "application/pdf",
                        ".png": "image/png",
                        ".jpg": "image/jpeg",
                        ".jpeg": "image/jpeg",
                        ".webp": "image/webp",
                        ".txt": "text/plain; charset=utf-8",
                        ".md": "text/plain; charset=utf-8",
                        ".eml": "text/plain; charset=utf-8",
                    }.get(ext)
                    inline = parts[5] == "view" and mime is not None
                    return self.send(
                        200,
                        row["original"],
                        mime if inline else "application/octet-stream",
                        f'{"inline" if inline else "attachment"}; filename="document-{did}{ext}"',
                    )
                if len(parts) == 5:
                    try:
                        doc = intake.get_doc(db, tid, did)
                        doc["agenda_preview_supported"] = fixture_agenda.supported(doc)
                        return self.send(200, doc)
                    except ValueError:
                        return self.send(404, {"error": "Document not found"})
        if len(parts) == 3 and parts[:2] == ["api", "trips"] and parts[2].isdigit():
            with connect() as db:
                t = db.execute("SELECT * FROM trips WHERE id=?", (parts[2],)).fetchone()
                if not t:
                    return self.send(404, {"error": "Trip not found"})
                result = dict(t)
                if ACCESS_DEMO:
                    user = access_demo.current(db, self.headers)
                    if not access_demo.rights(db, t["id"], user):
                        return self.send(404, {"error": "Trip not found"})
                    result.update(access_demo.info(db, t["id"], user))
                    result["unread_changes"] = access_demo.unread(db, t["id"], user)
                    result["attendees"] = access_demo.attendees(db, t["id"])
                    if result["can_manage_access"]:
                        result["grants"] = access_demo.grants(db, t["id"])
                for name, query in [
                    ("events", "day,start,id"),
                    ("travelers", "id"),
                    ("changes", "id DESC"),
                    ("destinations", "position,id"),
                    ("hotel_stays", "checkin_day,checkin_time,id"),
                ]:
                    filter_deleted = (
                        " AND deleted_at IS NULL"
                        if name in {"events", "hotel_stays"}
                        else ""
                    )
                    result[name] = [
                        dict(r)
                        for r in db.execute(
                            f"SELECT * FROM {name} WHERE trip_id=?{filter_deleted} ORDER BY {query}",
                            (t["id"],),
                        )
                    ]
                if ACCESS_DEMO:
                    cursor = access_demo.reviewed_through(db, t["id"], user)
                    for change in result["changes"]:
                        change["unreviewed"] = (
                            change["id"] > cursor
                            and change["actor_email"] != user["email"]
                        )
                result["deleted_events"] = [
                    dict(r)
                    for r in db.execute(
                        "SELECT id,title,day,deleted_at,reservation_id FROM events WHERE trip_id=? AND deleted_at IS NOT NULL ORDER BY deleted_at DESC,id",
                        (t["id"],),
                    )
                ]
                result["documents"] = intake.list_docs(db, t["id"])
                for doc in result["documents"]:
                    doc["agenda_review_complete"] = fixture_agenda.review_complete(
                        db, doc
                    )
                result["proposals"] = intake.list_proposals(db, t["id"])
                return self.send(200, result)
        files = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/style.css": ("style.css", "text/css"),
            "/app.js": ("app.js", "application/javascript"),
        }
        if path in files:
            f, mime = files[path]
            return self.send(200, (STATIC / f).read_bytes(), mime)
        self.send(404, {"error": "Not found"})

    def do_POST(self):
        try:
            path = urlsplit(self.path).path
            size = int(self.headers.get("Content-Length", "0"))
            limit = (
                7 * 1024 * 1024
                if re.fullmatch(r"/api/trips/\d+/documents", path)
                else 65536
            )
            if (
                not 0 < size <= limit
                or self.headers.get("Content-Type", "").split(";")[0]
                != "application/json"
            ):
                return self.send(400, {"error": "JSON body required"})
            p = json.loads(self.rfile.read(size))
            if not isinstance(p, dict):
                raise ValueError("Object required")
            path = urlsplit(self.path).path
            with connect() as db:
                user = None
                if ACCESS_DEMO:
                    if path == "/api/demo-session":
                        token, user = access_demo.login(db, p.get("email"))
                        return self.send(
                            200,
                            {"user": user},
                            cookie="waypoint_demo_session="
                            + token
                            + "; HttpOnly; SameSite=Strict; Path=/",
                        )
                    user = access_demo.current(db, self.headers)
                    if not user:
                        return self.send(
                            401, {"error": "Select a fictional demo account"}
                        )
                    if path == "/api/admin/users":
                        if user["role"] != "admin":
                            return self.send(403, {"error": "Administrator required"})
                        access_demo.manage_user(db, user, p)
                        db.commit()
                        return self.send(200, {"ok": True})
                    access_demo.attribute_changes(db, user)
                    match = re.match(r"^/api/trips/(\d+)(?:/|$)", path)
                    if match:
                        tid = int(match[1])
                        rights = access_demo.rights(db, tid, user)
                        admin_delete = (
                            user["role"] == "admin"
                            and path == f"/api/trips/{tid}/lifecycle"
                            and p.get("action") == "delete"
                        )
                        if not rights and not admin_delete:
                            return self.send(
                                403 if user["role"] == "admin" else 404,
                                {
                                    "error": (
                                        "Trip access is restricted"
                                        if user["role"] == "admin"
                                        else "Trip not found"
                                    )
                                },
                            )
                        if path == f"/api/trips/{tid}/reference-search":
                            return self.send(
                                200,
                                {
                                    "matches": demo_reference.search(
                                        db, tid, p.get("query")
                                    )
                                },
                            )
                        if path == f"/api/trips/{tid}/reference-answer":
                            return self.send(
                                200, demo_reference.answer(db, tid, p.get("query"))
                            )
                        if path == f"/api/trips/{tid}/reference-confirm":
                            if rights == "read":
                                return self.send(403, {"error": "Read-only access"})
                            result = demo_reference.confirm_status(db, tid, p)
                            db.commit()
                            return self.send(200, result)
                        if path == f"/api/trips/{tid}/acknowledge":
                            access_demo.acknowledge(db, tid, user, p.get("through"))
                            db.commit()
                            return self.send(200, {"ok": True})
                        if path == f"/api/trips/{tid}/access":
                            if rights != "owner":
                                return self.send(
                                    403,
                                    {"error": "Only the trip owner can change access"},
                                )
                            access_demo.grant(
                                db,
                                tid,
                                user,
                                p.get("email"),
                                p.get("permission"),
                                p.get("attendee", False),
                            )
                            db.commit()
                            return self.send(200, {"ok": True})
                        if rights == "read" and not admin_delete:
                            return self.send(403, {"error": "Read-only access"})
                if path == "/api/location-reference":
                    return self.send(
                        200,
                        {
                            "matches": location_reference.search(
                                p.get("kind"), p.get("query")
                            ),
                            "source": location_reference.source_status(p.get("kind")),
                        },
                    )
                if path == "/api/trips":
                    title = clean(p["title"])
                    destinations = p.get("destinations")
                    if destinations is not None:
                        if (
                            not isinstance(destinations, list)
                            or not 1 <= len(destinations) <= 30
                        ):
                            raise ValueError("Add between one and 30 destinations")
                        dest = " · ".join(
                            itinerary.destination_data(d)[0] for d in destinations
                        )
                    else:
                        dest = clean(p["destination"])
                    begin, end = date(p["start_date"]), date(p["end_date"])
                    state = p.get("state", "Proposed")
                    if not title or not dest or end < begin or state not in STATES:
                        raise ValueError("Invalid trip dates, title or status")
                    tid = db.execute(
                        "INSERT INTO trips(title,destination,start_date,end_date,state,description) VALUES(?,?,?,?,?,?)",
                        (
                            title,
                            dest,
                            begin,
                            end,
                            state,
                            clean(p.get("description", ""), 2000),
                        ),
                    ).lastrowid
                    if ACCESS_DEMO:
                        access_demo.assign(db, tid, user, p.get("owner_email"))
                        personal = p.get("personal_civilian_calendar", False)
                        if type(personal) is not bool:
                            raise ValueError("Invalid personal calendar option")
                        db.execute(
                            "UPDATE trips SET personal_civilian_calendar=? WHERE id=?",
                            (int(personal), tid),
                        )
                    if destinations:
                        for d in destinations:
                            itinerary.add_destination(db, tid, d)
                        db.execute(
                            "UPDATE trips SET destination=? WHERE id=?",
                            (itinerary.summary_destinations(db, tid), tid),
                        )
                    db.commit()
                    return self.send(201, {"id": tid})
                parts = path.strip("/").split("/")
                if (
                    len(parts) == 6
                    and parts[:2] == ["api", "trips"]
                    and parts[2].isdigit()
                    and parts[3] == "proposals"
                    and parts[4].isdigit()
                    and parts[5] == "review"
                ):
                    tid, pid = int(parts[2]), int(parts[4])
                    trip = db.execute(
                        "SELECT deleted_at FROM trips WHERE id=?", (tid,)
                    ).fetchone()
                    if not trip or trip["deleted_at"]:
                        return self.send(404, {"error": "Trip not found"})
                    intake.review_proposal(db, tid, pid, p)
                    db.commit()
                    return self.send(200, {"ok": True})
                if (
                    len(parts) == 6
                    and parts[:2] == ["api", "trips"]
                    and parts[2].isdigit()
                    and parts[3] == "documents"
                    and parts[4].isdigit()
                ):
                    tid, did = int(parts[2]), int(parts[4])
                    trip = db.execute(
                        "SELECT deleted_at FROM trips WHERE id=?", (tid,)
                    ).fetchone()
                    if not trip or trip["deleted_at"]:
                        return self.send(404, {"error": "Trip not found"})
                    if parts[5] in {"remove", "restore"}:
                        intake.document_lifecycle(db, tid, did, parts[5])
                        db.commit()
                        return self.send(200, {"ok": True})
                    if parts[5] == "analyze":
                        doc = intake.get_doc(db, tid, did)
                        if doc["status"] != "Pending":
                            raise ValueError("Only pending documents can be analyzed")
                        values = (
                            intake.draft(doc["source_text"], doc["instruction"])
                            if doc["instruction"]
                            else intake.draft(doc["source_text"])
                        )
                        intake.save_draft(db, tid, did, values)
                        db.commit()
                        return self.send(200, {"ok": True})
                    if parts[5] == "extract":
                        extracted = intake.refresh_extraction(db, tid, did)
                        db.commit()
                        return self.send(200, {"extracted": extracted})
                    if parts[5] in {"fixture-preview", "fixture-import"}:
                        full_trip = db.execute(
                            "SELECT * FROM trips WHERE id=?", (tid,)
                        ).fetchone()
                        result = (
                            fixture_agenda.preview(db, full_trip, did, TYPES)
                            if parts[5] == "fixture-preview"
                            else fixture_agenda.apply(
                                db, full_trip, did, p.get("indices"), TYPES
                            )
                        )
                        db.commit()
                        return self.send(200, result)
                    if parts[5] == "review":
                        intake.review(db, tid, did, p)
                        db.commit()
                        return self.send(200, {"ok": True})
                    if parts[5] == "suggest":
                        doc = intake.get_doc(db, tid, did)
                        if doc["status"] != "Approved":
                            raise ValueError(
                                "Approve the source before extracting suggestions"
                            )
                        values, model = intake.proposal_draft(doc["source_text"])
                        result = intake.add_proposals(db, tid, did, values, model)
                        db.commit()
                        return self.send(200, result)
                    if parts[5] == "proposals":
                        result = intake.add_proposals(db, tid, did, [p])
                        db.commit()
                        return self.send(200, result)
                if (
                    len(parts) == 4
                    and parts[:2] == ["api", "trips"]
                    and parts[2].isdigit()
                ):
                    tid = int(parts[2])
                    trip = db.execute(
                        "SELECT * FROM trips WHERE id=?", (tid,)
                    ).fetchone()
                    if not trip:
                        return self.send(404, {"error": "Trip not found"})
                    if parts[3] == "lifecycle":
                        if (
                            ACCESS_DEMO
                            and p.get("action") == "purge"
                            and access_demo.rights(db, tid, user) != "owner"
                        ):
                            return self.send(
                                403,
                                {
                                    "error": "Only the owner can permanently delete a trip"
                                },
                            )
                        change_trip_lifecycle(db, trip, p)
                        db.commit()
                        return self.send(200, {"ok": True})
                    if trip["deleted_at"]:
                        return self.send(
                            409, {"error": "Restore the trip before editing it"}
                        )
                    if parts[3] == "edit":
                        if ACCESS_DEMO and "personal_civilian_calendar" in p:
                            if access_demo.rights(db, tid, user) != "owner":
                                return self.send(
                                    403,
                                    {
                                        "error": "Only the owner can select personal civilian calendar inclusion"
                                    },
                                )
                            personal = p["personal_civilian_calendar"]
                            if type(personal) is not bool:
                                raise ValueError("Invalid personal calendar option")
                            db.execute(
                                "UPDATE trips SET personal_civilian_calendar=? WHERE id=?",
                                (int(personal), tid),
                            )
                        edit_trip(db, trip, p)
                        db.commit()
                        return self.send(200, {"ok": True})
                    if parts[3] == "documents":
                        did, duplicate = intake.upload(db, tid, p)
                        if (
                            not duplicate
                            and p.get("store_now") is True
                            and p.get("purpose") in {"trip", "engagement"}
                        ):
                            intake.review(db, tid, did, {"action": "approve"})
                        db.commit()
                        return self.send(
                            200 if duplicate else 201,
                            {"id": did, "duplicate": duplicate},
                        )
                    if parts[3] == "destinations":
                        if (
                            db.execute(
                                "SELECT COUNT(*) FROM destinations WHERE trip_id=?",
                                (tid,),
                            ).fetchone()[0]
                            >= 30
                        ):
                            raise ValueError("Maximum of 30 destinations")
                        did = itinerary.add_destination(db, tid, p)
                        db.execute(
                            "UPDATE trips SET destination=? WHERE id=?",
                            (itinerary.summary_destinations(db, tid), tid),
                        )
                        db.commit()
                        return self.send(201, {"id": did})
                    if parts[3] == "hotel-stays":
                        sid = itinerary.save_stay(db, trip, p)
                        db.commit()
                        return self.send(201, {"id": sid})
                    if parts[3] == "event-action":
                        itinerary.event_action(db, trip, p)
                        db.commit()
                        return self.send(200, {"ok": True})
                    if parts[3] == "travelers":
                        if ACCESS_DEMO:
                            raise ValueError(
                                "Use Share / access to assign fictional attendees by email"
                            )
                        name, role = clean(p["name"]), clean(p["role"])
                        if not name or not role:
                            raise ValueError("Name and role required")
                        db.execute(
                            "INSERT INTO travelers(trip_id,name,role) VALUES(?,?,?)",
                            (tid, name, role),
                        )
                        return self.send(201, {"ok": True})
                    if parts[3] in {"events", "events-preview"}:
                        before = (
                            db.execute(
                                "SELECT * FROM events WHERE id=? AND trip_id=? AND deleted_at IS NULL",
                                (p["id"], tid),
                            ).fetchone()
                            if p.get("id")
                            else None
                        )
                        if p.get("id") and not before:
                            return self.send(404, {"error": "Event not found"})
                        if before and before["reservation_id"]:
                            raise ValueError(
                                "Edit linked check-in/out through the hotel stay"
                            )
                        # Old clients may omit new fields; preserve previously explicit information.
                        if before:
                            p = {**dict(before), **p}
                        event = itinerary.normalize_event(db, trip, p, TYPES)
                        if parts[3] == "events-preview":
                            return self.send(200, {"event": event})
                        itinerary.write_event(
                            db, tid, event, before["id"] if before else None
                        )
                        fields = (
                            itinerary.changed_fields(before, event) if before else []
                        )
                        if not before or fields:
                            detail = (
                                f"Updated: {event['title']} — " + ", ".join(fields)
                                if before
                                else f"Added: {event['title']}"
                            )
                            db.execute(
                                "INSERT INTO changes(trip_id,detail) VALUES(?,?)",
                                (tid, detail),
                            )
                        db.commit()
                        return self.send(201, {"ok": True})
            self.send(404, {"error": "Not found"})
        except (ValueError, KeyError, TypeError, sqlite3.Error) as e:
            self.send(
                400,
                {"error": str(e) if isinstance(e, ValueError) else "Invalid request"},
            )


if __name__ == "__main__":
    init()
    port = int(os.environ.get("WAYPOINT_PORT", "8790" if ACCESS_DEMO else "8788"))
    print(f"Waypoint local demo: http://127.0.0.1:{port}", flush=True)
    RetentionServer(("127.0.0.1", port), Handler).serve_forever()
