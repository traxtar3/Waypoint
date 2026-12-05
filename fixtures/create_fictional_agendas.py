"""Generate clearly fictional civilian agenda fixtures using standard PDF syntax."""

from pathlib import Path
import subprocess

OUT = Path(__file__).resolve().parent
NAVY = "0.09 0.16 0.24"
TEAL = "0.05 0.40 0.43"
GRAY = "0.32 0.36 0.41"
LIGHT = "0.92 0.96 0.97"


def literal(s):
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def text(x, y, s, size=11, bold=False, color=NAVY):
    return f'{color} rg BT /{"F2" if bold else "F1"} {size} Tf {x} {y} Td ({literal(s)}) Tj ET\n'


def rect(x, y, w, h, color):
    return f"{color} rg {x} {y} {w} {h} re f\n"


def line(x, y, w):
    return f"0.82 0.86 0.89 RG 0.6 w {x} {y} m {x+w} {y} l S\n"


def page_header(title, subtitle, tag):
    return (
        rect(0, 0, 612, 792, "1 1 1")
        + rect(0, 700, 612, 92, NAVY)
        + text(42, 756, "FICTIONAL VALIDATION FIXTURE", 10, True, "0.45 0.90 0.90")
        + text(42, 725, title, 23, True, "1 1 1")
        + text(42, 675, subtitle, 12, True)
        + text(42, 653, tag, 10, False, GRAY)
    )


def footer(n, total):
    return (
        line(42, 54, 528)
        + text(
            42, 34, "SYNTHETIC CIVILIAN EVENT | NOT A REAL RESERVATION", 9, True, GRAY
        )
        + text(520, 34, f"{n} / {total}", 9, False, GRAY)
    )


def write_pdf(path, pages):
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
    ]
    kids = []
    for content in pages:
        p = len(objects) + 1
        c = p + 1
        kids.append(p)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {c} 0 R >>".encode()
        )
        stream = content.encode("ascii")
        objects.append(
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"endstream"
        )
    objects[1] = (
        f'<< /Type /Pages /Count {len(kids)} /Kids [{" ".join(f"{x} 0 R" for x in kids)}] >>'.encode()
    )
    data = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    loc = len(data)
    data.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        data.extend(f"{off:010d} 00000 n \n".encode())
    data.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{loc}\n%%EOF\n".encode()
    )
    path.write_bytes(data)


def table_agenda():
    s = page_header(
        "Community Arts Forum",
        "Monday, March 8, 2027",
        "All times local | Fictional Northport Community Hall",
    )
    s += (
        rect(42, 602, 528, 32, TEAL)
        + text(53, 614, "TIME", 10, True, "1 1 1")
        + text(145, 614, "ACTIVITY", 10, True, "1 1 1")
        + text(395, 614, "VENUE", 10, True, "1 1 1")
    )
    rows = [
        ("08:30-09:00", "Registration and refreshments", "Lobby"),
        ("09:00-09:45", "Welcome and program overview", "Room A"),
        ("10:00-11:00", "Inclusive arts workshop", "Room A"),
        ("11:15-12:00", "Volunteer engagement panel", "Room B"),
        ("12:00-13:00", "Lunch break", "Atrium"),
        ("13:00-14:00", "Community project planning", "Room A"),
        ("14:15-14:45", "Closing discussion", "Room A"),
    ]
    y = 570
    for i, (time, activity, venue) in enumerate(rows):
        if i % 2 == 0:
            s += rect(42, y - 20, 528, 48, LIGHT)
        s += (
            text(53, y, time, 10, True)
            + text(145, y, activity, 11)
            + text(395, y, venue, 11)
            + line(42, y - 20, 528)
        )
        y -= 48
    s += (
        text(42, 199, "Venue address: 10 Imaginary Lane, Fictional Northport", 11, True)
        + text(
            42,
            176,
            "Attire: casual. Bring a notebook. All details invented for testing.",
            10,
            False,
            GRAY,
        )
        + footer(1, 1)
    )
    return s


def itinerary_page(day, subtitle, items, n):
    s = page_header("Regional Garden Symposium", day, subtitle)
    y = 615
    for time, title, detail in items:
        s += (
            rect(42, y - 49, 6, 60, TEAL)
            + text(60, y, time, 11, True, TEAL)
            + text(166, y, title, 13, True)
            + text(166, y - 20, detail, 10, False, GRAY)
            + line(42, y - 49, 528)
        )
        y -= 82
    return s + footer(n, 2)


def image_agenda():
    s = (
        rect(0, 0, 612, 792, "0.97 0.95 0.90")
        + rect(0, 650, 612, 142, "0.15 0.28 0.18")
        + text(38, 750, "FICTIONAL EVENT FLYER", 12, True, "0.78 0.91 0.75")
        + text(38, 712, "Neighborhood Repair Cafe", 25, True, "1 1 1")
        + text(38, 682, "Friday, March 12, 2027", 16, True, "1 1 1")
        + text(38, 619, "Fictional Lakeside Makerspace", 16, True)
        + text(38, 594, "22 Pretend Avenue, Fictional Lakeside", 12, False, GRAY)
    )
    rows = [
        ("9:00 AM", "Welcome and safety briefing"),
        ("9:30 AM", "Basic sewing demonstration"),
        ("11:00 AM", "Community repair challenge"),
        ("12:30 PM", "Wrap-up and feedback"),
    ]
    y = 546
    for tm, title in rows:
        s += (
            rect(38, y - 36, 536, 56, "1 1 1")
            + text(52, y, tm, 14, True, TEAL)
            + text(175, y, title, 13, True)
        )
        y -= 73
    s += (
        text(38, 218, "End time: 1:00 PM", 12, True)
        + text(38, 192, "Open to all. Materials provided.", 12)
        + text(
            38,
            86,
            "All times local. This flyer is entirely fictional.",
            10,
            False,
            GRAY,
        )
    )
    return s


if __name__ == "__main__":
    write_pdf(OUT / "faux-agenda-01-community-arts-forum.pdf", [table_agenda()])
    write_pdf(
        OUT / "faux-agenda-02-garden-symposium.pdf",
        [
            itinerary_page(
                "Wednesday, March 10, 2027",
                "Day 1 | Fictional Riverbend Botanical Center",
                [
                    ("08:45-09:15", "Check-in", "Main foyer"),
                    ("09:15-10:00", "Opening remarks", "Glasshouse auditorium"),
                    ("10:30-11:45", "Native plant workshop", "Teaching garden"),
                    ("13:00-14:00", "Soil health discussion", "Studio 2"),
                    ("14:15-15:00", "Group reflection", "Studio 2"),
                ],
                1,
            ),
            itinerary_page(
                "Thursday, March 11, 2027",
                "Day 2 | Fictional Riverbend Botanical Center",
                [
                    ("09:00-10:15", "Water-wise gardening", "Studio 1"),
                    ("10:30-11:30", "Seed exchange", "Courtyard"),
                    ("11:30-12:30", "Lunch", "Cafe"),
                    ("13:00-14:00", "Project showcase", "Auditorium"),
                    ("TBD", "Optional garden tour", "Meet at foyer; time not assigned"),
                ],
                2,
            ),
        ],
    )
    tmp = OUT / "_flyer-render.pdf"
    write_pdf(tmp, [image_agenda()])
    subprocess.run(
        [
            "sips",
            "-s",
            "format",
            "png",
            "-Z",
            "1600",
            str(tmp),
            "--out",
            str(OUT / "faux-agenda-03-repair-cafe.png"),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    tmp.unlink()
