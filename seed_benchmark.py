"""Fictional benchmark for a detailed, multi-day trip book. No source travel records."""

import app
from hoku_env import env
import re

KEY = "fictional_book_benchmark_v1"


def seed():
    app.init()
    with app.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT value FROM settings WHERE key=?", (KEY,)).fetchone()
        if prior:
            return int(prior[0])
        tid = db.execute(
            "INSERT INTO trips(title,destination,start_date,end_date,state,description) VALUES(?,?,?,?,?,?)",
            (
                "Community partnerships tour · benchmark",
                "Northport & Lakeside (fictional)",
                "2027-03-08",
                "2027-03-12",
                "Planning",
                "FICTIONAL BENCHMARK • Five-day civilian engagement programme with travel, lodging, meetings, attire, supporting notes and schedule changes.",
            ),
        ).lastrowid
        rows = [
            (
                "08",
                "08:00",
                "09:30",
                "Flight",
                "Outbound flight",
                "Example Airport",
                "Reservation: DEMO-A1; carrier: Sample Air; all data fictional",
                "Confirmed",
            ),
            (
                "08",
                "10:00",
                "10:45",
                "Transit",
                "Transfer to hotel",
                "Northport",
                "Ground travel; estimate only",
                "Confirmed",
            ),
            (
                "08",
                "11:00",
                "11:30",
                "Lodging",
                "Hotel check-in",
                "Example Hotel",
                "Reservation: DEMO-H1",
                "Confirmed",
            ),
            (
                "08",
                "14:00",
                "15:00",
                "Meeting",
                "Welcome session",
                "Community Center",
                "Attire: business casual; objective: introduce participants; POC: sample coordinator",
                "Confirmed",
            ),
            (
                "08",
                "17:00",
                "18:00",
                "Meal",
                "Team dinner",
                "Example Café",
                "Attire: casual",
                "Tentative",
            ),
            (
                "09",
                "08:30",
                "09:15",
                "Meeting",
                "Community art forum",
                "Northport Library",
                "Attire: business casual; read-ahead: fictional programme overview",
                "Confirmed",
            ),
            (
                "09",
                "09:15",
                "09:45",
                "Other",
                "Comfort break and notes",
                "",
                "Capture action items",
                "Confirmed",
            ),
            (
                "09",
                "10:00",
                "11:00",
                "Meeting",
                "Education roundtable",
                "Northport Library",
                "POC: sample host; objective: discuss public workshops",
                "Confirmed",
            ),
            (
                "09",
                "11:30",
                "12:30",
                "Meal",
                "Working lunch",
                "Sample Café",
                "Attire: business casual",
                "Tentative",
            ),
            (
                "09",
                "13:00",
                "14:00",
                "Meeting",
                "Workshop planning",
                "Community Center",
                "Talking points: accessibility and volunteers",
                "Tentative",
            ),
            (
                "09",
                "14:00",
                "14:30",
                "Other",
                "Administrative buffer",
                "",
                "Review notes",
                "Confirmed",
            ),
            (
                "10",
                "08:00",
                "08:30",
                "Lodging",
                "Hotel check-out",
                "Example Hotel",
                "Reservation: DEMO-H1",
                "Confirmed",
            ),
            (
                "10",
                "09:00",
                "10:30",
                "Transit",
                "Intercity rail transfer",
                "Sample Station",
                "Reservation: DEMO-R1",
                "Confirmed",
            ),
            (
                "10",
                "11:00",
                "11:30",
                "Lodging",
                "Hotel check-in",
                "Lakeside Example Inn",
                "Reservation: DEMO-H2",
                "Confirmed",
            ),
            (
                "10",
                "13:00",
                "14:00",
                "Meeting",
                "Arts exhibit planning",
                "Lakeside Gallery",
                "Attire: business casual; POC: sample gallery coordinator",
                "Confirmed",
            ),
            (
                "10",
                "14:30",
                "15:00",
                "Other",
                "Read-ahead review",
                "",
                "Review mock talking points",
                "Tentative",
            ),
            (
                "11",
                "09:00",
                "10:00",
                "Meeting",
                "Volunteer programme workshop",
                "Lakeside Library",
                "Attire: business casual; objective: discuss volunteer training",
                "Confirmed",
            ),
            (
                "11",
                "10:15",
                "11:00",
                "Meeting",
                "Accessibility discussion",
                "Lakeside Library",
                "Discussion: inclusive facilities",
                "Tentative",
            ),
            (
                "11",
                "11:30",
                "12:30",
                "Meal",
                "Working lunch",
                "Sample Restaurant",
                "",
                "Confirmed",
            ),
            (
                "11",
                "13:30",
                "14:30",
                "Meeting",
                "Community partnership review",
                "Lakeside Gallery",
                "POC: sample host; prepare fictional summary",
                "Confirmed",
            ),
            (
                "11",
                "15:00",
                "16:00",
                "Other",
                "Follow-up notes",
                "",
                "Capture action items",
                "Tentative",
            ),
            (
                "12",
                "08:00",
                "08:30",
                "Lodging",
                "Hotel check-out",
                "Lakeside Example Inn",
                "Reservation: DEMO-H2",
                "Confirmed",
            ),
            (
                "12",
                "09:00",
                "10:00",
                "Transit",
                "Transfer to airport",
                "Sample Airport",
                "Estimate only",
                "Confirmed",
            ),
            (
                "12",
                "12:00",
                "14:00",
                "Flight",
                "Return flight",
                "Example Airport",
                "Reservation: DEMO-A2; carrier: Sample Air",
                "Confirmed",
            ),
        ]
        for d, s, e, k, t, l, n, st in rows:
            match = re.fullmatch(r"Reservation: (DEMO-[A-Z0-9]+)(?:; (.*))?", n)
            confirmation = match[1] if match else ""
            notes = (match[2] or "") if match else n
            db.execute(
                "INSERT INTO events(trip_id,day,start,end,kind,title,location,notes,status,confirmation_number) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (tid, "2027-03-" + d, s, e, k, t, l, notes, st, confirmation),
            )
        db.execute(
            "INSERT INTO changes(trip_id,detail) VALUES(?,?)",
            (tid, "Loaded fictional benchmark fixture"),
        )
        db.execute(
            "INSERT INTO demo_trip_owners VALUES(?,'alex@example.invalid')", (tid,)
        )
        db.execute("INSERT INTO settings(key,value) VALUES(?,?)", (KEY, str(tid)))
        return tid


if __name__ == "__main__":
    if not env("DB"):
        raise SystemExit(
            "Set HOKU_DB to a throwaway database file first; sample trips don't belong in the live one."
        )
    print("Benchmark trip ID:", seed())
