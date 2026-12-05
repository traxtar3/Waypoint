"""Sample documents for the built-in sample trip in a brand-new development database."""

import base64

import intake

REFERENCE_TEXTS = {
    "fictional-workshop-brief.txt": "The fictional community arts workshop focuses on accessibility, volunteer training, and inclusive participation.\nSuggested discussion: accessible signage and clear instructions for first-time participants.\nPreparation: read the workshop handout and collect feedback on inclusive design.",
    "fictional-community-feedback.txt": "Fictional feedback: participants value accessible registration forms, flexible seating, and welcoming introductions.\nSuggested follow-up: identify opportunities to improve volunteer training and share resources.\nThe project is a community arts demonstration, with all details invented for testing.",
}
BIO_NAME = "fictional-avery-rowan-bio.txt"
BIO_TEXT = "Fictional speaker profile: Avery Rowan.\nAvery Rowan earned a degree in public arts administration from fictional Northport College.\nAvery coordinates imaginary community arts workshops and volunteers."


def seed(db, tid):
    for name, source in REFERENCE_TEXTS.items():
        did, duplicate = intake.upload(
            db,
            tid,
            {
                "filename": name,
                "content": base64.b64encode(source.encode()).decode(),
                "purpose": "trip",
            },
        )
        if not duplicate:
            db.execute(
                "UPDATE documents SET status='Approved',category='Reference' WHERE id=?",
                (did,),
            )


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
            "purpose": "engagement",
            "event_id": row["id"],
        },
    )
    if not duplicate:
        db.execute(
            "UPDATE documents SET status='Approved',category='Reference' WHERE id=?",
            (did,),
        )
    db.execute("INSERT INTO settings VALUES('fictional_bio_v1','1')")
