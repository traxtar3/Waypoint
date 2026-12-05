"""Trip assistant: answers questions from one trip's own details.

The model sees the trip's agenda, hotel stays, travelers and saved documents, and
must cite what it used. Citations are checked against what was actually sent, so
the browser can link only to real items. The assistant only reads; it never
changes the trip.
"""

import json
import re

import ai

# Budget for document text in one prompt (characters). The agenda is always sent.
DOCUMENT_BUDGET = 14_000
CHUNK = 1_500
MAX_EVENTS = 400
MAX_HISTORY = 4
STOPWORDS = set(
    "a an and are at be by can do does for from has have how i in is it me my of on or"
    " our the their there to us was we what when where which who why will with you your"
    " trip".split()
)

SYSTEM = (
    "You are the trip assistant in Waypoint, a trip planner shared by a group of "
    "friends. Answer the question using only the trip details provided: the agenda, "
    "hotel stays, travelers and document excerpts. Every item has an ID in square "
    "brackets, such as [E12], [H3] or [D5]. If the details don't contain the answer, "
    "say so plainly and don't guess. Be brief and practical; give dates, times, "
    "places and confirmation numbers when they help. Times are local to the place "
    "they happen. Reply with JSON only: "
    '{"answer": "your answer", "sources": ["E12", "D5"]} where sources lists the '
    "IDs you relied on."
)


def _words(text):
    return {
        w
        for w in re.findall(r"[a-z0-9]+", text.lower())
        if len(w) > 1 and w not in STOPWORDS
    }


def _chunks(text):
    """Split text into pieces of about CHUNK characters at line breaks."""
    pieces, current = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > CHUNK:
            if current:
                pieces.append(current)
                current = ""
            pieces.append(line[:CHUNK])
            line = line[CHUNK:]
        if len(current) + len(line) > CHUNK and current:
            pieces.append(current)
            current = ""
        current += line
    if current.strip():
        pieces.append(current)
    return pieces


def _event_line(e, places):
    when = f"{e['day']} {e['start']}"
    end_day = e["end_day"] or e["day"]
    when += f" to {end_day + ' ' if end_day != e['day'] else ''}{e['end']}"
    zones = dict.fromkeys(z for z in (e["start_zone"], e["end_zone"]) if z)
    if zones:
        when += " (" + " → ".join(zones) + ")"
    parts = [f"[E{e['id']}] {when}", e["kind"], e["title"]]
    if e["kind"] == "Flight":
        route = " ".join(
            x
            for x in (
                e["carrier"],
                e["flight_number"],
                (
                    f"{e['departure_airport']}→{e['arrival_airport']}"
                    if e["departure_airport"] or e["arrival_airport"]
                    else ""
                ),
            )
            if x
        )
        if route:
            parts.append(route)
        for label, key in (
            ("departure terminal", "departure_terminal"),
            ("departure gate", "departure_gate"),
            ("arrival terminal", "arrival_terminal"),
            ("arrival gate", "arrival_gate"),
        ):
            if e[key]:
                parts.append(f"{label} {e[key]}")
    city = places.get(e["destination_id"] or e["origin_id"])
    if city and e["kind"] != "Flight":
        parts.append(city)
    for label, key in (
        ("at", "location"),
        ("status", "status"),
        ("confirmation", "confirmation_number"),
        ("notes", "notes"),
    ):
        if e[key]:
            parts.append(f"{label}: {e[key]}")
    return " · ".join(parts)


def gather(db, trip, attendees=()):
    """Collect the trip's details: (context text for the model, {id: source})."""
    tid = trip["id"]
    sources = {}
    lines = [
        f"Trip: {trip['title']}",
        f"Dates: {trip['start_date']} to {trip['end_date']} · Status: {trip['state']}",
    ]
    if trip["description"]:
        lines.append("Description: " + trip["description"])
    places = {
        r["id"]: r["name"]
        for r in db.execute(
            "SELECT id,name,zone FROM destinations WHERE trip_id=? ORDER BY position,id",
            (tid,),
        )
    }
    if places:
        lines.append("Destinations: " + "; ".join(places.values()))
    if attendees:
        lines.append(
            "Travelers: " + ", ".join(f"{a['name']} ({a['email']})" for a in attendees)
        )

    lines.append("\nHotel stays:")
    stays = db.execute(
        "SELECT * FROM hotel_stays WHERE trip_id=? AND deleted_at IS NULL ORDER BY checkin_day,checkin_time,id",
        (tid,),
    ).fetchall()
    for s in stays:
        key = f"H{s['id']}"
        sources[key] = {"kind": "stay", "id": s["id"], "title": s["title"]}
        detail = [
            f"[{key}] {s['title']}",
            f"check-in {s['checkin_day']} {s['checkin_time']}",
            f"check-out {s['checkout_day']} {s['checkout_time']}",
            places.get(s["destination_id"], ""),
        ]
        for label, field in (
            ("at", "location"),
            ("status", "status"),
            ("confirmation", "confirmation_number"),
            ("notes", "notes"),
        ):
            if s[field]:
                detail.append(f"{label}: {s[field]}")
        lines.append(" · ".join(d for d in detail if d))
    if not stays:
        lines.append("(none)")

    lines.append("\nAgenda:")
    events = db.execute(
        "SELECT * FROM events WHERE trip_id=? AND deleted_at IS NULL AND reservation_id IS NULL ORDER BY day,start,id LIMIT ?",
        (tid, MAX_EVENTS),
    ).fetchall()
    for e in events:
        sources[f"E{e['id']}"] = {
            "kind": "event",
            "id": e["id"],
            "title": e["title"],
        }
        lines.append(_event_line(e, places))
    if not events:
        lines.append("(none)")

    docs = db.execute(
        "SELECT id,filename,title,category,summary,source_text FROM documents WHERE trip_id=? AND status='Approved' AND deleted_at IS NULL ORDER BY id",
        (tid,),
    ).fetchall()
    return "\n".join(lines), sources, docs


def select_excerpts(docs, question, budget=DOCUMENT_BUDGET):
    """Pick the document passages most related to the question, within budget."""
    total = sum(len(d["source_text"]) for d in docs)
    picked = {}
    if total <= budget:
        for d in docs:
            if d["source_text"].strip():
                picked[d["id"]] = [d["source_text"]]
        return picked
    wanted = _words(question)
    scored = []
    for d in docs:
        for i, piece in enumerate(_chunks(d["source_text"])):
            score = len(wanted & _words(piece))
            if score:
                scored.append((-score, d["id"], i, piece))
    scored.sort()
    used = 0
    for _, did, i, piece in scored:
        if used + len(piece) > budget:
            continue
        picked.setdefault(did, []).append((i, piece))
        used += len(piece)
    return {did: [p for _, p in sorted(items)] for did, items in picked.items()}


def _clean_history(history):
    if not isinstance(history, list):
        return []
    turns = []
    for item in history[-MAX_HISTORY:]:
        if not isinstance(item, dict):
            continue
        q, a = item.get("question"), item.get("answer")
        if isinstance(q, str) and isinstance(a, str) and q.strip():
            turns.append((q.strip()[:1000], a.strip()[:2000]))
    return turns


def ask(db, trip, question, history=None, attendees=(), cfg=None):
    """Answer a question about the trip. Returns {answer, sources, model}."""
    if not isinstance(question, str) or not question.strip():
        raise ValueError("Type a question")
    question = question.strip()
    if len(question) > 1000:
        raise ValueError("Question is too long")
    context, sources, docs = gather(db, trip, attendees)
    excerpts = select_excerpts(docs, question)
    doc_lines = ["\nSaved documents:"]
    for d in docs:
        key = f"D{d['id']}"
        sources[key] = {
            "kind": "document",
            "id": d["id"],
            "title": d["title"] or d["filename"],
        }
        header = f"[{key}] {d['title'] or d['filename']} ({d['category']}, file {d['filename']})"
        if d["summary"]:
            header += " · Summary: " + d["summary"]
        doc_lines.append(header)
        for piece in excerpts.get(d["id"], []):
            doc_lines.append(f"Excerpt from [{key}]:\n{piece.strip()}")
    if not docs:
        doc_lines.append("(none)")
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": context + "\n".join(doc_lines)},
        {
            "role": "assistant",
            "content": "I have the trip details. What's the question?",
        },
    ]
    for q, a in _clean_history(history):
        messages.append({"role": "user", "content": q})
        messages.append(
            {"role": "assistant", "content": json.dumps({"answer": a, "sources": []})}
        )
    messages.append({"role": "user", "content": question})
    text, model = ai.chat(cfg or ai.defaults(), "assistant", messages, max_tokens=700)
    try:
        reply = ai.parse_json(text)
        answer = reply.get("answer")
        cited = reply.get("sources") or []
    except (ValueError, AttributeError):
        # Some models ignore the JSON instruction; accept a plain-text answer.
        answer, cited = text, re.findall(r"\[([EHD]\d+)\]", text)
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError(f"{model} returned an empty answer")
    if not isinstance(cited, list):
        cited = []
    cited += re.findall(r"\[([EHD]\d+)\]", answer)
    used = [
        sources[c]
        for c in dict.fromkeys(str(c).strip("[] ") for c in cited)
        if c in sources
    ]
    # IDs are for linking, not for reading.
    answer = re.sub(r"\s*\[(?:[EHD]\d+(?:,\s*)?)+\]", "", answer).strip()
    return {"answer": answer[:4000], "sources": used, "model": model}
