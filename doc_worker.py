"""Background processing of uploaded documents.

Uploading only stores the file. This worker then reads it (text, or images with
the vision model), asks the model for a title, summary and agenda items, and adds
the agenda items that check out. One document is processed at a time, because a
local model handles one request at a time anyway. Model calls happen outside any
database transaction.
"""

import queue
import threading
import traceback

import ai
import doc_reader
import intake

_queue = queue.Queue()
_lock = threading.Lock()
_thread = None


def start(connect, types):
    """Start the worker and queue documents left unfinished by a restart."""
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            return
        _thread = threading.Thread(
            target=_run, args=(connect, types), name="doc-worker", daemon=True
        )
        _thread.start()
    with connect() as db:
        for row in db.execute(
            "SELECT id FROM documents WHERE status='Processing' AND deleted_at IS NULL ORDER BY id"
        ):
            _queue.put(row["id"])


def enqueue(did):
    _queue.put(did)


def _run(connect, types):
    while True:
        did = _queue.get()
        try:
            process(connect, types, did)
        except Exception:  # Keep the worker alive; the document shows the error.
            traceback.print_exc()
            try:
                with connect() as db:
                    db.execute(
                        "UPDATE documents SET status='Failed',error='Unexpected error while reading this document' WHERE id=? AND status='Processing'",
                        (did,),
                    )
            except Exception:
                traceback.print_exc()


def _fail(connect, did, message):
    with connect() as db:
        db.execute(
            "UPDATE documents SET status='Failed',error=? WHERE id=? AND status='Processing'",
            (message, did),
        )


def process(connect, types, did):
    """Read one document and add its agenda items. Safe to call again (rescan)."""
    with connect() as db:
        doc = db.execute(
            "SELECT * FROM documents WHERE id=? AND deleted_at IS NULL AND status='Processing'",
            (did,),
        ).fetchone()
        if not doc:
            return
        trip = db.execute(
            "SELECT * FROM trips WHERE id=? AND deleted_at IS NULL", (doc["trip_id"],)
        ).fetchone()
        if not trip:
            return
        cfg = ai.config(db)
        places = [
            r["name"]
            for r in db.execute(
                "SELECT name FROM destinations WHERE trip_id=? ORDER BY position,id",
                (trip["id"],),
            )
        ]
    text = doc["source_text"] or ""
    note = doc["extraction_note"] or ""
    # Images, and PDFs with little or no text (scans), are read with a vision model.
    if len(text.strip()) < 40:
        images = intake.images_for(doc["filename"], doc["original"])
        if images:
            try:
                text, vision_model = intake.transcribe(cfg, images)
                note = f"Text read from {'image' if len(images) == 1 else f'{len(images)} page images'} by {vision_model}."
            except ValueError as exc:
                return _fail(connect, did, f"Couldn't read the image: {exc}")
        elif doc["filename"].lower().endswith(".pdf"):
            return _fail(
                connect,
                did,
                "No readable text in this PDF, and its pages couldn't be read as images.",
            )
    if not text.strip():
        return _fail(connect, did, "No readable text in this document.")
    try:
        result = doc_reader.analyze(
            cfg,
            trip,
            places,
            doc["filename"],
            text,
            types,
            want_items=doc["purpose"] != "engagement",
        )
    except ValueError as exc:
        with connect() as db:
            # Keep any text read from an image, so the assistant can still use it.
            db.execute(
                "UPDATE documents SET source_text=?,extraction_note=? WHERE id=?",
                (text, note, did),
            )
        return _fail(connect, did, str(exc))
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        doc = db.execute(
            "SELECT * FROM documents WHERE id=? AND deleted_at IS NULL AND status='Processing'",
            (did,),
        ).fetchone()
        trip = (
            db.execute(
                "SELECT * FROM trips WHERE id=? AND deleted_at IS NULL",
                (doc["trip_id"],),
            ).fetchone()
            if doc
            else None
        )
        if not doc or not trip:
            return
        # Changes made here are credited to the person who added the document.
        if doc["uploaded_by"]:
            db.create_function("waypoint_actor", 0, lambda: doc["uploaded_by"])
            db.execute(
                """CREATE TEMP TRIGGER IF NOT EXISTS waypoint_change_actor AFTER INSERT ON main.changes
                WHEN NEW.actor_email IS NULL BEGIN UPDATE changes SET actor_email=waypoint_actor() WHERE id=NEW.id; END"""
            )
        title = result["title"] or doc["filename"]
        added, not_added = doc_reader.add_items(
            db, trip, did, result["items"], types, title
        )
        doc_reader.record(
            db, trip, did, added, not_added, result["mentioned"], result["note"]
        )
        db.execute(
            "UPDATE documents SET status='Approved',error='',title=?,category=?,summary=?,model=?,source_text=?,extraction_note=?,reviewed_at=CURRENT_TIMESTAMP WHERE id=?",
            (
                title,
                result["category"],
                result["summary"],
                result["model"],
                text,
                note,
                did,
            ),
        )
        db.execute(
            "INSERT INTO changes(trip_id,detail) VALUES(?,?)",
            (
                trip["id"],
                f"Document added: {title}"
                + (
                    f" ({len(added)} agenda item{'s' if len(added) != 1 else ''} added)"
                    if added
                    else ""
                ),
            ),
        )
