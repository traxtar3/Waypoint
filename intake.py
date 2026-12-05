"""Document storage and text extraction. Originals are always preserved.

Reading documents with a model (summaries, agenda items, image reading) happens
in the background; see doc_worker.py.
"""

import base64
import binascii
import hashlib
import io
import json
import re
import struct
import sys
import zlib
from email import policy
from email.parser import BytesParser
from pathlib import Path
import ai

# Keep the prototype's optional PDF reader independent of other local services.
_deps = Path(__file__).resolve().parent / ".deps"
if _deps.is_dir():
    sys.path.insert(0, str(_deps))

MAX_BYTES = 5 * 1024 * 1024
MAX_TEXT = 60_000
CATEGORIES = {"Reservation", "Agenda", "Correspondence", "Reference", "Other"}
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp"}
MAX_PDF_IMAGE_PAGES = 10


def migrate(db):
    db.execute("""CREATE TABLE IF NOT EXISTS documents(
      id INTEGER PRIMARY KEY, trip_id INTEGER NOT NULL REFERENCES trips(id), filename TEXT NOT NULL,
      sha256 TEXT NOT NULL, original BLOB NOT NULL, source_text TEXT NOT NULL DEFAULT '',
      extraction_note TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'Pending',
      title TEXT NOT NULL DEFAULT '', category TEXT NOT NULL DEFAULT 'Other', summary TEXT NOT NULL DEFAULT '',
      model TEXT NOT NULL DEFAULT '', created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      reviewed_at TEXT, UNIQUE(trip_id,sha256))""")
    columns = {r["name"] for r in db.execute("PRAGMA table_info(documents)")}
    for name, definition in {
        "purpose": "TEXT NOT NULL DEFAULT 'trip'",
        "instruction": "TEXT NOT NULL DEFAULT ''",
        "event_id": "INTEGER REFERENCES events(id)",
        "deleted_at": "TEXT",
        "uploaded_by": "TEXT",
        "error": "TEXT NOT NULL DEFAULT ''",
    }.items():
        if name not in columns:
            db.execute(f"ALTER TABLE documents ADD COLUMN {name} {definition}")
    # Documents no longer wait for a review step: older pending ones count as saved.
    db.execute("UPDATE documents SET status='Approved' WHERE status='Pending'")
    # Kept so existing databases stay compatible; preparation suggestions were retired.
    db.execute("""CREATE TABLE IF NOT EXISTS preparation_proposals(
      id INTEGER PRIMARY KEY, trip_id INTEGER NOT NULL REFERENCES trips(id),
      document_id INTEGER NOT NULL REFERENCES documents(id), kind TEXT NOT NULL,
      draft_title TEXT NOT NULL, draft_detail TEXT NOT NULL, evidence TEXT NOT NULL,
      title TEXT NOT NULL, detail TEXT NOT NULL, fingerprint TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'Pending', model TEXT NOT NULL DEFAULT '',
      created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, reviewed_at TEXT,
      UNIQUE(trip_id,document_id,fingerprint))""")


def extract(filename, raw):
    ext = Path(filename).suffix.lower()
    if ext in {".txt", ".md"}:
        return raw.decode("utf-8-sig", errors="replace")[:MAX_TEXT], ""
    if ext == ".eml":
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        plain = msg.get_body(preferencelist=("plain",)) if msg.is_multipart() else msg
        content = (
            plain.get_content()
            if plain and plain.get_content_type() == "text/plain"
            else ""
        )
        if not isinstance(content, str):
            content = ""
        return ("Subject: " + str(msg.get("Subject", "")) + "\n\n" + content)[
            :MAX_TEXT
        ], "Attachments preserved in original; not interpreted in this phase."
    if ext == ".pdf":
        if not raw.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF signature")
        try:
            from pypdf import PdfReader
        except ImportError:
            return (
                "",
                "PDF preserved. Text extraction requires the optional pypdf package.",
            )
        try:
            reader = PdfReader(io.BytesIO(raw))
            parts = []
            remaining = MAX_TEXT
            for page in list(reader.pages)[:100]:
                value = (page.extract_text() or "")[:remaining]
                parts.append(value)
                remaining -= len(value)
                if remaining <= 0:
                    break
            return (
                "\n".join(parts)[:MAX_TEXT],
                "",
            )
        except Exception:
            return "", "PDF preserved, but extraction failed."
    if ext in {".png", ".jpg", ".jpeg", ".webp"}:
        valid = (
            (ext == ".png" and raw.startswith(b"\x89PNG\r\n\x1a\n"))
            or (ext in {".jpg", ".jpeg"} and raw.startswith(b"\xff\xd8\xff"))
            or (ext == ".webp" and raw.startswith(b"RIFF") and raw[8:12] == b"WEBP")
        )
        if not valid:
            raise ValueError("Invalid image signature")
        return "", "Image: read with the vision model."
    raise ValueError("Supported files: TXT, MD, EML, PDF, PNG, JPEG and WEBP")


def upload(db, tid, p):
    filename = Path(str(p.get("filename", ""))).name
    if (
        not filename
        or len(filename) > 200
        or any(ord(c) < 32 or ord(c) == 127 for c in filename)
    ):
        raise ValueError("Invalid filename")
    try:
        raw = base64.b64decode(p.get("content", ""), validate=True)
    except (TypeError, ValueError, binascii.Error):
        raise ValueError("Invalid uploaded file") from None
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("Files must be between 1 byte and 5 MB")
    purpose = p.get("purpose", "trip")
    if purpose == "plan":  # Older clients: "review for agenda" is now automatic.
        purpose = "trip"
    instruction = p.get("instruction", "")
    eid = p.get("event_id")
    if (
        purpose not in {"trip", "engagement", "plan"}
        or not isinstance(instruction, str)
        or len(instruction) > 4000
    ):
        raise ValueError("Invalid document destination or instructions")
    if purpose == "engagement":
        if (
            not eid
            or not db.execute(
                "SELECT 1 FROM events WHERE id=? AND trip_id=? AND deleted_at IS NULL",
                (eid, tid),
            ).fetchone()
        ):
            raise ValueError("Select an engagement in this trip")
    else:
        eid = None
    digest = hashlib.sha256(raw).hexdigest()
    old = db.execute(
        "SELECT id,deleted_at,title FROM documents WHERE trip_id=? AND sha256=?",
        (tid, digest),
    ).fetchone()
    if old and not old["deleted_at"]:
        return old["id"], True
    text, note = extract(filename, raw)
    if old:
        db.execute(
            "UPDATE documents SET deleted_at=NULL,status='Processing',error='',reviewed_at=NULL,purpose=?,instruction=?,event_id=?,source_text=?,extraction_note=? WHERE id=? AND trip_id=?",
            (purpose, instruction.strip(), eid, text, note, old["id"], tid),
        )
        db.execute(
            "INSERT INTO changes(trip_id,detail) VALUES(?,?)",
            (tid, "File re-added: " + old["title"]),
        )
        return old["id"], False
    doc = db.execute(
        "INSERT INTO documents(trip_id,filename,sha256,original,source_text,extraction_note,title,purpose,instruction,event_id,status) VALUES(?,?,?,?,?,?,?,?,?,?,'Processing')",
        (
            tid,
            filename,
            digest,
            raw,
            text,
            note,
            filename,
            purpose,
            instruction.strip(),
            eid,
        ),
    ).lastrowid
    return doc, False


def list_docs(db, tid):
    return [
        dict(r)
        for r in db.execute(
            "SELECT id,filename,sha256,status,error,title,category,summary,model,created,reviewed_at,extraction_note,purpose,instruction,event_id,deleted_at FROM documents WHERE trip_id=? ORDER BY id DESC",
            (tid,),
        )
    ]


def get_doc(db, tid, did):
    row = db.execute(
        "SELECT id,filename,source_text,extraction_note,status,error,title,category,summary,model,created,reviewed_at,purpose,instruction,event_id,sha256,original FROM documents WHERE trip_id=? AND id=? AND deleted_at IS NULL",
        (tid, did),
    ).fetchone()
    if not row:
        raise ValueError("Document not found")
    result = dict(row)
    raw = result.pop("original")
    result["source_integrity"] = hashlib.sha256(raw).hexdigest() == result["sha256"]
    return result


def refresh_extraction(db, tid, did):
    doc = get_doc(db, tid, did)
    if not doc["source_integrity"]:
        raise ValueError("Source integrity check failed")
    raw = db.execute(
        "SELECT original FROM documents WHERE id=? AND trip_id=?", (did, tid)
    ).fetchone()[0]
    source, note = extract(doc["filename"], raw)
    db.execute(
        "UPDATE documents SET source_text=?,extraction_note=? WHERE id=? AND trip_id=?",
        (source, note, did, tid),
    )
    return bool(source.strip())


def document_lifecycle(db, tid, did, action):
    row = db.execute(
        "SELECT title,deleted_at FROM documents WHERE trip_id=? AND id=?", (tid, did)
    ).fetchone()
    if not row:
        raise ValueError("Document not found")
    if action == "remove":
        db.execute(
            "DELETE FROM preparation_proposals WHERE trip_id=? AND document_id=?",
            (tid, did),
        )
        db.execute("DELETE FROM document_agenda WHERE document_id=?", (did,))
        db.execute("DELETE FROM documents WHERE trip_id=? AND id=?", (tid, did))
        detail = "File permanently deleted"
    elif action == "restore" and row["deleted_at"]:
        db.execute(
            "UPDATE documents SET deleted_at=NULL WHERE trip_id=? AND id=?", (tid, did)
        )
        detail = "File restored"
    else:
        return
    db.execute(
        "INSERT INTO changes(trip_id,detail) VALUES(?,?)",
        (tid, detail + ": " + row["title"]),
    )


def _png(width, height, gray, pixels):
    """Encode raw 8-bit RGB or gray pixels as PNG (no imaging library needed)."""
    channels = 1 if gray else 3
    stride = width * channels
    if len(pixels) < stride * height:
        return None
    rows = b"".join(
        b"\x00" + pixels[y * stride : (y + 1) * stride] for y in range(height)
    )

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 0 if gray else 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def pdf_page_images(raw, limit=MAX_PDF_IMAGE_PAGES):
    """The largest image on each page of a scanned PDF, as PNG or JPEG bytes.

    Handles JPEG-compressed scans and plain 8-bit RGB/gray images; other image
    encodings are skipped.
    """
    try:
        from pypdf import PdfReader
    except ImportError:
        return []
    images = []
    try:
        reader = PdfReader(io.BytesIO(raw))
        for page in list(reader.pages)[:limit]:
            best = None
            xobjects = (page.get("/Resources") or {}).get("/XObject") or {}
            for ref in xobjects.values():
                obj = ref.get_object()
                if obj.get("/Subtype") != "/Image":
                    continue
                filters = obj.get("/Filter")
                filters = filters if isinstance(filters, list) else [filters]
                w, h = int(obj.get("/Width", 0)), int(obj.get("/Height", 0))
                data = None
                if filters and filters[-1] == "/DCTDecode":
                    data = obj._data if len(filters) == 1 else None
                elif int(obj.get("/BitsPerComponent", 0)) == 8 and obj.get(
                    "/ColorSpace"
                ) in ("/DeviceRGB", "/DeviceGray"):
                    data = _png(
                        w, h, obj.get("/ColorSpace") == "/DeviceGray", obj.get_data()
                    )
                if data and (not best or w * h > best[0]):
                    best = (w * h, data)
            if best:
                images.append(best[1])
    except Exception:
        return images
    return images


def images_for(filename, raw):
    """Images to read with a vision model: the image itself or a scanned PDF's pages."""
    ext = Path(filename).suffix.lower()
    if ext in IMAGE_TYPES:
        return [raw]
    if ext == ".pdf":
        return pdf_page_images(raw)
    return []


def transcribe(cfg, images):
    """Read the text in images with a vision model. Returns (text, model)."""
    texts, model = [], ""
    for n, image in enumerate(images, 1):
        text, model = ai.chat(
            cfg,
            "images",
            [
                {
                    "role": "user",
                    "content": "Transcribe all the text in this image exactly, keeping its layout as plain text lines. If it's a photo without text, describe what it shows in one or two sentences. Reply with the text only.",
                    "images": [base64.b64encode(image).decode()],
                }
            ],
            json_mode=False,
            max_tokens=3000,
        )
        label = f"[Page {n}]\n" if len(images) > 1 else ""
        texts.append(label + text.strip())
    return "\n\n".join(texts)[:MAX_TEXT], model
