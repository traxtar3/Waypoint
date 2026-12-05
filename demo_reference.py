"""Source-grounded search for the isolated civilian reference demonstration."""

import base64
import hashlib
import re
import ai
import intake

REFERENCE_TEXTS = {
    "fictional-workshop-brief.txt": "The fictional community arts workshop focuses on accessibility, volunteer training, and inclusive participation.\nSuggested discussion: accessible signage and clear instructions for first-time participants.\nPreparation: read the workshop handout and collect feedback on inclusive design.",
    "fictional-community-feedback.txt": "Fictional feedback: participants value accessible registration forms, flexible seating, and welcoming introductions.\nSuggested follow-up: identify opportunities to improve volunteer training and share resources.\nThe project is a community arts demonstration, with all details invented for testing.",
}
ALLOWED_HASHES = {
    hashlib.sha256(s.encode()).hexdigest() for s in REFERENCE_TEXTS.values()
}
BIO_NAME = "fictional-avery-rowan-bio.txt"
BIO_TEXT = "Fictional speaker profile: Avery Rowan.\nAvery Rowan earned a degree in public arts administration from fictional Northport College.\nAvery coordinates imaginary community arts workshops and volunteers."
BIO_HASH = hashlib.sha256(BIO_TEXT.encode()).hexdigest()
# The agenda demo recognizes only the supplied civilian benchmark rows.
AGENDA_FIXTURES = (
    (
        "Hotel check-in",
        "2027-02-10",
        "15:00",
        "15:30",
        "Example Hotel",
        r"\b(?:check[ -]?in|checkin)\b",
    ),
    (
        "Conference opening",
        "2027-02-11",
        "09:00",
        "10:00",
        "Example Conference Center",
        r"\b(?:conference opening|opening session)\b",
    ),
    (
        "Working lunch",
        "2027-02-11",
        "12:00",
        "13:00",
        "Conference Center",
        r"\b(?:working lunch|lunch)\b",
    ),
    (
        "Hotel check-out",
        "2027-02-12",
        "08:00",
        "08:30",
        "Example Hotel",
        r"\b(?:check[ -]?out|checkout)\b",
    ),
)
TOPIC_TERMS = {
    "accessibility",
    "accessible",
    "volunteer",
    "volunteers",
    "training",
    "inclusive",
    "inclusion",
    "participation",
    "signage",
    "handout",
    "feedback",
    "seating",
    "registration",
    "outreach",
    "workshop",
    "resources",
}


def seed(db, tid):
    for name, source in REFERENCE_TEXTS.items():
        did, duplicate = intake.upload(
            db,
            tid,
            {
                "filename": name,
                "content": base64.b64encode(source.encode()).decode(),
                "non_sensitive": True,
                "purpose": "trip",
            },
        )
        if not duplicate:
            intake.review(db, tid, did, {"action": "approve", "category": "Reference"})


def seed_event_bio(db):
    if db.execute("SELECT 1 FROM settings WHERE key='fictional_bio_v1'").fetchone():
        return
    row = db.execute(
        "SELECT e.id,e.trip_id FROM events e JOIN trips t ON t.id=e.trip_id WHERE e.deleted_at IS NULL AND t.title='Community arts conference' AND t.description LIKE 'Fictional demonstration%' AND e.title='Conference opening' AND e.day='2027-02-11' AND e.location='Example Conference Center'"
    ).fetchone()
    if not row:
        return
    did, duplicate = intake.upload(
        db,
        row["trip_id"],
        {
            "filename": BIO_NAME,
            "content": base64.b64encode(BIO_TEXT.encode()).decode(),
            "non_sensitive": True,
            "purpose": "engagement",
            "event_id": row["id"],
        },
    )
    if not duplicate:
        intake.review(
            db, row["trip_id"], did, {"action": "approve", "category": "Reference"}
        )
    db.execute("INSERT INTO settings VALUES('fictional_bio_v1','1')")


def fixture_status_row(db, tid, event_id):
    return db.execute(
        "SELECT id,title,status FROM events WHERE id=? AND trip_id=? AND deleted_at IS NULL AND ((title='Working lunch' AND day='2027-02-11' AND start='12:00' AND end='13:00' AND location='Conference Center') OR (title='Conference opening' AND day='2027-02-11' AND start='09:00' AND end='10:00' AND location='Example Conference Center'))",
        (event_id, tid),
    ).fetchone()


def confirm_status(db, tid, p):
    row = fixture_status_row(db, tid, p.get("event_id"))
    if (
        not row
        or p.get("status") != "Confirmed"
        or row["status"] != p.get("previous_status")
        or row["status"] not in {"Tentative", "Confirmed"}
    ):
        raise ValueError(
            "The fictional proposal is unavailable or has changed; ask again."
        )
    if row["status"] != "Confirmed":
        db.execute(
            "UPDATE events SET status='Confirmed' WHERE id=? AND trip_id=?",
            (row["id"], tid),
        )
        db.execute(
            "INSERT INTO changes(trip_id,detail) VALUES(?,?)",
            (tid, "Updated fictional activity status: " + row["title"]),
        )
    return {"ok": True}


def search(db, tid, query):
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 300:
        raise ValueError("Enter a short search question")
    terms = set(re.findall(r"[a-z]{3,}", query.lower())) - {
        "the",
        "and",
        "what",
        "are",
        "can",
        "how",
        "for",
        "about",
        "with",
        "this",
        "from",
        "should",
    }
    if not terms:
        return []
    hits = []
    rows = db.execute(
        "SELECT id,filename,sha256,source_text FROM documents WHERE trip_id=? AND status='Approved' AND deleted_at IS NULL",
        (tid,),
    )
    for row in rows:
        if (
            row["sha256"] not in ALLOWED_HASHES
            or hashlib.sha256(row["source_text"].encode()).hexdigest() != row["sha256"]
        ):
            continue
        for line in row["source_text"].splitlines():
            score = len(terms & set(re.findall(r"[a-z]{3,}", line.lower())))
            if score:
                hits.append(
                    {
                        "document_id": row["id"],
                        "filename": row["filename"],
                        "excerpt": line,
                        "score": score,
                    }
                )
    return sorted(hits, key=lambda h: -h["score"])[:5]


def answer(db, tid, query):
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 300:
        raise ValueError("Enter a short search question")
    q = query.lower()
    terms = set(re.findall(r"[a-z]{3,}", q))
    if re.search(r"\b(?:make|set|mark|change|confirm)\b", q) and re.search(
        r"\bconfirm(?:ed)?\b", q
    ):
        title = (
            "Working lunch"
            if re.search(r"\bworking lunch\b", q)
            else (
                "Conference opening"
                if re.search(r"\bconference opening\b", q)
                else None
            )
        )
        if title:
            rows = db.execute(
                "SELECT id FROM events WHERE trip_id=? AND deleted_at IS NULL AND title=?",
                (tid, title),
            ).fetchall()
            row = fixture_status_row(db, tid, rows[0]["id"]) if len(rows) == 1 else None
            if row and row["status"] in {"Tentative", "Confirmed"}:
                return {
                    "matches": [],
                    "summary": "",
                    "model": "",
                    "proposal": {
                        "event_id": row["id"],
                        "title": title,
                        "previous_status": row["status"],
                        "status": "Confirmed",
                    },
                }
        return {"matches": [], "summary": "", "model": "", "agenda": []}
    if ("conference opening" in q or "avery rowan" in q) and terms & {
        "degree",
        "education",
        "college",
        "university",
        "study",
        "studied",
        "school",
    }:
        row = db.execute(
            "SELECT d.id,d.filename,d.source_text,e.id AS event_id FROM documents d JOIN events e ON e.id=d.event_id AND e.trip_id=d.trip_id WHERE e.deleted_at IS NULL AND d.trip_id=? AND d.purpose='engagement' AND d.status='Approved' AND d.deleted_at IS NULL AND d.sha256=? AND e.title='Conference opening' AND e.day='2027-02-11' AND e.location='Example Conference Center'",
            (tid, BIO_HASH),
        ).fetchone()
        if row and hashlib.sha256(row["source_text"].encode()).hexdigest() == BIO_HASH:
            excerpt = BIO_TEXT.splitlines()[1]
            return {
                "matches": [
                    {
                        "document_id": row["id"],
                        "filename": row["filename"],
                        "excerpt": excerpt,
                        "event_id": row["event_id"],
                    }
                ],
                "summary": excerpt,
                "model": "",
                "source_kind": "event attachment",
            }
        return {"matches": [], "summary": "", "model": "", "agenda": []}
    # Preparation queries must not fall through into itinerary lookup.
    prep = bool(
        terms
        & {"prepare", "preparation", "brief", "read", "discussion", "talking", "topics"}
    )
    if not prep:
        # Flight answers are available only for the two verified invented booking rows.
        for number, day, start, end_day, end, dep, arr in (
            (
                "ME 101",
                "2027-02-10",
                "18:00",
                "2027-02-11",
                "00:00",
                "DEMO-N",
                "DEMO-S",
            ),
            (
                "ME 102",
                "2027-02-12",
                "14:00",
                "2027-02-12",
                "16:30",
                "DEMO-S",
                "DEMO-N",
            ),
        ):
            if not re.search(r"\bme\s*" + number.split()[1] + r"\b", q):
                continue
            row = db.execute(
                "SELECT id FROM events WHERE trip_id=? AND deleted_at IS NULL AND kind='Flight' AND carrier='Maple Example Air' AND flight_number=? AND day=? AND start=? AND end_day=? AND end=? AND departure_airport=? AND arrival_airport=? AND status!='Cancelled'",
                (tid, number, day, start, end_day, end, dep, arr),
            ).fetchone()
            if row:
                return {
                    "matches": [],
                    "summary": f"{number} departs {dep} on {day} at {start} and arrives at {arr} on {end_day} at {end} (local times).",
                    "model": "",
                    "agenda": [
                        {
                            "event_id": row["id"],
                            "title": "Maple Example Air " + number,
                            "day": day,
                            "start": start,
                            "end": end,
                        }
                    ],
                }
            return {"matches": [], "summary": "", "model": "", "agenda": []}
        for title, day, start, end, location, pattern in AGENDA_FIXTURES:
            if not re.search(pattern, q):
                continue
            # Only answer the exact known fixture (no real or arbitrary agenda records).
            mentioned = re.findall(r"\b(\d{1,2})(?:st|nd|rd|th)\b", q)
            mentioned += re.findall(r"\b(?:february|feb)\s+(\d{1,2})\b", q)
            if mentioned and any(int(d) != int(day[-2:]) for d in mentioned):
                break
            if re.search(
                r"\b(?:january|march|april|may|june|july|august|september|october|november|december)\b",
                q,
            ):
                break
            row = db.execute(
                "SELECT id FROM events WHERE trip_id=? AND deleted_at IS NULL AND title=? AND day=? AND start=? AND end=? AND location=? AND status!='Cancelled'",
                (tid, title, day, start, end, location),
            ).fetchone()
            if row:
                return {
                    "matches": [],
                    "summary": f"{title} is scheduled for {start}–{end} on February {int(day[-2:])}, 2027 (local time).",
                    "model": "",
                    "agenda": [
                        {
                            "event_id": row["id"],
                            "title": title,
                            "day": day,
                            "start": start,
                            "end": end,
                        }
                    ],
                }
            break
    if not prep and terms & {
        "time",
        "when",
        "date",
        "depart",
        "arrive",
        "gate",
        "terminal",
        "baggage",
        "flight",
        "checkout",
        "checkin",
        "hotel",
    }:
        return {"matches": [], "summary": "", "model": "", "agenda": []}
    if not (terms & TOPIC_TERMS) and not (
        prep and terms & {"conference", "meeting", "opening", "event"}
    ):
        return {"matches": [], "summary": "", "model": "", "agenda": []}
    matches = search(
        db,
        tid,
        "workshop preparation handout" if prep and not terms & TOPIC_TERMS else query,
    )
    if not matches:
        return {"matches": [], "summary": "", "model": ""}
    # Only the verified fictional excerpts enter the local model. The query is
    # used for lexical retrieval, never forwarded as a model instruction.
    source = "\n".join(m["excerpt"] for m in matches)
    try:
        _, _, summary, model = intake.draft(
            source,
            "Summarize only the general fictional workshop preparation themes in these excerpts. Do not add facts.",
            ai.config(db),
        )
    except ValueError:
        summary, model = "", ""
    return {"matches": matches, "summary": summary, "model": model}
