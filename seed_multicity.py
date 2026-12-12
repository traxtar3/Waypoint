"""Create an independent, explicitly fictional time-zone/date-line benchmark."""

import app
from hoku_env import env
import itinerary

KEY = "fictional_multicity_benchmark_v1"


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
                "Date-line tour · fictional benchmark",
                "Fictional Pacific and central cities",
                "2027-04-01",
                "2027-04-09",
                "Planning",
                "Synthetic civilian itinerary for testing multiple cities, hotel bookings and local calendar dates. Not a real route or reservation.",
            ),
        ).lastrowid
        a, b, c = [
            itinerary.add_destination(db, tid, {"name": name, "zone": zone})
            for name, zone in [
                ("Fictional City A", "Pacific/Honolulu"),
                ("Fictional City B", "Pacific/Kiritimati"),
                ("Fictional City C", "UTC"),
            ]
        ]
        db.execute(
            "UPDATE trips SET destination=? WHERE id=?",
            (itinerary.summary_destinations(db, tid), tid),
        )
        trip = db.execute("SELECT * FROM trips WHERE id=?", (tid,)).fetchone()
        flights = [
            ("Sample leg 1", "2027-04-01", "09:00", "2027-04-02", "17:00", a, b),
            ("Sample leg 2", "2027-04-04", "12:00", "2027-04-04", "03:00", b, c),
            ("Sample leg 3", "2027-04-06", "14:00", "2027-04-07", "11:00", c, b),
            ("Sample leg 4", "2027-04-08", "17:00", "2027-04-07", "23:00", b, a),
        ]
        for i, (title, day, start, end_day, end, origin, dest) in enumerate(flights, 1):
            ev = itinerary.normalize_event(
                db,
                trip,
                dict(
                    title=title,
                    kind="Flight",
                    day=day,
                    start=start,
                    end_day=end_day,
                    end=end,
                    origin_id=origin,
                    destination_id=dest,
                    carrier="Example Carrier",
                    flight_number=f"DEMO-{i}",
                    confirmation_number=f"DEMO-F{i}",
                    departure_airport="DEMO-" + str(i),
                    arrival_airport="DEMO-" + str(i + 1),
                    departure_terminal="Sample T1",
                    arrival_terminal="Sample T2",
                    departure_gate="Sample G1" if i == 1 else "",
                    status="Confirmed",
                ),
                app.TYPES,
            )
            itinerary.write_event(db, tid, ev)
        for i, (title, dest, ci, co) in enumerate(
            [
                ("Sample Hotel B1", b, "2027-04-02", "2027-04-04"),
                ("Sample Hotel C", c, "2027-04-04", "2027-04-06"),
                ("Sample Hotel B2", b, "2027-04-07", "2027-04-08"),
            ],
            1,
        ):
            itinerary.save_stay(
                db,
                trip,
                dict(
                    title=title,
                    destination_id=dest,
                    checkin_day=ci,
                    checkin_time="18:00",
                    checkout_day=co,
                    checkout_time="10:00",
                    confirmation_number=f"DEMO-H{i}",
                ),
            )
        db.execute(
            "INSERT INTO demo_trip_owners VALUES(?,'alex@example.invalid')", (tid,)
        )
        db.execute("INSERT INTO settings(key,value) VALUES(?,?)", (KEY, str(tid)))
        db.execute(
            "INSERT INTO changes(trip_id,detail) VALUES(?,?)",
            (tid, "Loaded synthetic multi-city benchmark"),
        )
        return tid


if __name__ == "__main__":
    if not env("DB"):
        raise SystemExit(
            "Set HOKU_DB to a throwaway database file first; sample trips don't belong in the live one."
        )
    print("Multi-city benchmark trip ID:", seed())
