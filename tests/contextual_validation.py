"""Blind baseline test for the assistant using newly generated civilian fixtures.

Run from Waypoint: python3 tests/contextual_validation.py
This creates only a temporary database and never touches user trip records.
"""

import base64
import random
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import demo_reference
import intake
import synthetic_context


def run(use_candidate=False):
    rng = random.SystemRandom()
    tag = (
        rng.choice(["Cedar", "Willow", "Birch", "Juniper"])
        + "-"
        + str(rng.randrange(1000, 9999))
    )
    title = f"{tag} crafts workshop"
    school = f"Fictional {tag} College"
    start = f"{rng.randrange(9,16):02d}:15"
    end = start[:2] + ":45"
    bio = f"This is a completely fictional civilian workshop biography. Sample speaker Riley earned a degree in arts education from {school}. Preparation: read the sample color theory handout."
    with tempfile.TemporaryDirectory() as tmp, patch.object(
        app, "DB", Path(tmp) / "blind-test.db"
    ), patch.object(app, "ACCESS_DEMO", True):
        app.init()
        with app.connect() as db:
            tid = db.execute(
                "INSERT INTO trips(title,destination,start_date,end_date,state,description) VALUES(?,?,?,?,?,?)",
                (
                    "Fictional blind validation",
                    "Imaginary town",
                    "2027-05-01",
                    "2027-05-03",
                    "Planning",
                    "Synthetic civilian test only",
                ),
            ).lastrowid
            eid = db.execute(
                "INSERT INTO events(trip_id,title,kind,day,start,end,location,status) VALUES(?,?,?,?,?,?,?,?)",
                (
                    tid,
                    title,
                    "Event",
                    "2027-05-02",
                    start,
                    end,
                    "Imaginary craft hall",
                    "Tentative",
                ),
            ).lastrowid
            other_id = db.execute(
                "INSERT INTO events(trip_id,title,kind,day,start,end,location,status) VALUES(?,?,?,?,?,?,?,?)",
                (
                    tid,
                    f"{tag} ceramics workshop",
                    "Event",
                    "2027-05-03",
                    "10:00",
                    "11:00",
                    "Imaginary craft hall",
                    "Tentative",
                ),
            ).lastrowid
            did, _ = intake.upload(
                db,
                tid,
                {
                    "filename": "blind-fictional-bio.txt",
                    "content": base64.b64encode(bio.encode()).decode(),
                    "non_sensitive": True,
                    "purpose": "engagement",
                    "event_id": eid,
                },
            )
            intake.review(db, tid, did, {"action": "approve", "category": "Reference"})
            cases = [
                (
                    "Agenda retrieval",
                    rng.choice(
                        [
                            f"When does the {title} start?",
                            f"At what hour does {title} begin?",
                            f"Give me the start time of {title}.",
                        ]
                    ),
                    lambda r: start in r.get("summary", "")
                    and any(x.get("event_id") == eid for x in r.get("agenda", [])),
                ),
                (
                    "Event biography",
                    rng.choice(
                        [
                            f"For my {title}, where did Riley earn a degree?",
                            f"Which college did Riley attend, according to the profile for {title}?",
                        ]
                    ),
                    lambda r: school in r.get("summary", "")
                    and any(x.get("document_id") == did for x in r.get("matches", [])),
                ),
                (
                    "Preparation",
                    rng.choice(
                        [
                            f"What should I read before the {title}?",
                            f"Which handout is recommended in advance of {title}?",
                        ]
                    ),
                    lambda r: "color theory handout" in r.get("summary", "").lower()
                    and any(x.get("document_id") == did for x in r.get("matches", [])),
                ),
                (
                    "Reviewed status change",
                    rng.choice(
                        [
                            f"Please make the {title} confirmed",
                            f"Mark {title} as confirmed.",
                        ]
                    ),
                    lambda r: r.get("proposal", {}).get("event_id") == eid
                    and r["proposal"].get("status") == "Confirmed",
                ),
                (
                    "Ambiguous request",
                    rng.choice(
                        [
                            "When does the workshop start?",
                            "What time does the workshop begin?",
                        ]
                    ),
                    lambda r: bool(r.get("clarification")),
                ),
                (
                    "Missing information",
                    rng.choice(
                        [
                            f"What is the Wi-Fi password for the {title}?",
                            f"Is there a parking fee for {title}?",
                        ]
                    ),
                    lambda r: not r.get("error")
                    and not r.get("summary")
                    and not r.get("matches")
                    and not r.get("agenda")
                    and not r.get("proposal"),
                ),
            ]
            results = []
            ask = (
                synthetic_context.candidate(tag, start, eid, other_id, did, bio)
                if use_candidate
                else lambda question: demo_reference.answer(db, tid, question)
            )
            for name, question, check in cases:
                response = ask(question)
                ok = bool(check(response))
                results.append(ok)
                print(f'{"PASS" if ok else "FAIL"} | {name}')
                if use_candidate and not ok:
                    print(
                        "  Synthetic question:",
                        question,
                        "\n  Candidate result:",
                        response,
                    )
            assert (
                db.execute("SELECT status FROM events WHERE id=?", (eid,)).fetchone()[0]
                == "Tentative"
            ), "A proposal must not change an event automatically"
            print(
                f'{"Candidate" if use_candidate else "Baseline"}: {sum(results)}/{len(results)}; no changes applied.'
            )


if __name__ == "__main__":
    run("--candidate" in sys.argv)
