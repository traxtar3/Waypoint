"""Native Word (.docx) rendering of a trip book."""

from datetime import date
from io import BytesIO
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED
import re

SECTIONS = (
    ("cover", "Cover page"),
    ("overview", "Trip overview"),
    ("agenda", "Daily agenda"),
    ("preparation", "Preparation notes"),
)
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def safe_text(value):
    return escape(
        re.sub(
            r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]",
            "",
            str(value or ""),
        )
    )


def paragraph(
    text="",
    style="Normal",
    *,
    page=False,
    bold=False,
    color=None,
    fill=None,
    center=False,
    keep=False,
):
    props = f'<w:pStyle w:val="{style}"/>'
    if keep:
        props += "<w:keepNext/>"
    if page:
        props += "<w:pageBreakBefore/>"
    if fill:
        props += f'<w:shd w:val="clear" w:fill="{fill}"/>'
    if center:
        props += '<w:jc w:val="center"/>'
    rp = ("<w:b/>" if bold else "") + (f'<w:color w:val="{color}"/>' if color else "")
    content = "<w:br/>".join(
        f'<w:t xml:space="preserve">{safe_text(line)}</w:t>'
        for line in str(text or "").splitlines() or [""]
    )
    return f"<w:p><w:pPr>{props}</w:pPr><w:r><w:rPr>{rp}</w:rPr>{content}</w:r></w:p>"


def table_row(values, widths, *, header=False, day=False):
    cells = []
    if day:
        widths = [sum(widths)]
    for value, width in zip(values, widths):
        shade = "404040" if header else "808080" if day else None
        props = f'<w:tcW w:w="{width}" w:type="dxa"/>'
        if day:
            props += '<w:gridSpan w:val="3"/>'
        if shade:
            props += f'<w:shd w:val="clear" w:fill="{shade}"/>'
        cells.append(
            f'<w:tc><w:tcPr>{props}<w:vAlign w:val="top"/></w:tcPr>{paragraph(value,"TableText",bold=header or day,color="FFFFFF" if shade else None,keep=day)}</w:tc>'
        )
    rowprops = "<w:cantSplit/>" + ("<w:tblHeader/>" if header else "")
    return f'<w:tr><w:trPr>{rowprops}</w:trPr>{"".join(cells)}</w:tr>'


def table(rows, widths):
    grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)
    return (
        f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/>'
        '<w:tblBorders><w:bottom w:val="single" w:sz="4" w:color="B6B6B6"/><w:insideH w:val="single" w:sz="4" w:color="B6B6B6"/></w:tblBorders>'
        '<w:tblLayout w:type="fixed"/><w:tblCellMar><w:top w:w="80" w:type="dxa"/><w:left w:w="100" w:type="dxa"/><w:bottom w:w="80" w:type="dxa"/><w:right w:w="100" w:type="dxa"/></w:tblCellMar>'
        f'</w:tblPr><w:tblGrid>{grid}</w:tblGrid>{"".join(rows)}</w:tbl>'
    )


def date_label(value):
    d = date.fromisoformat(value)
    return f"{d:%b} {d.day}, {d.year}"


def long_date_label(value):
    d = date.fromisoformat(value)
    return f"{d:%A}, {d:%B} {d.day}, {d.year}"


def word_book(book, selected):
    keys = {key for key, _ in SECTIONS}
    if not selected or not set(selected) <= keys:
        raise ValueError("Select valid trip book sections")
    selected = set(selected)
    body = []

    def heading(title):
        body.append(
            paragraph(
                title,
                "Heading1",
                page=bool(body),
                color="FFFFFF",
                fill="0F4761",
                keep=True,
            )
        )

    dates = date_label(book["start_date"]) + " – " + date_label(book["end_date"])
    if "cover" in selected:
        body.append(paragraph("Trip book", "Heading2", center=True))
        body.append(paragraph(book["title"], "Title", center=True, fill="82B2DE"))
        body.append(paragraph(book["destination"], center=True))
        body.append(paragraph(dates, center=True))
        labels = [
            label for key, label in SECTIONS if key != "cover" and key in selected
        ]
        if labels:
            body.append(
                paragraph(
                    "Contents", "Heading1", fill="0F4761", color="FFFFFF", keep=True
                )
            )
            body.extend(paragraph(f"{i}. {label}") for i, label in enumerate(labels, 1))
    if "overview" in selected:
        heading("Trip overview")
        widths = [2700, 7110]
        body.append(
            table(
                [
                    table_row(row, widths)
                    for row in [
                        ("Trip", book["title"]),
                        ("Destination", book["destination"]),
                        ("Dates", dates),
                        ("Reference", book.get("trip_reference", "")),
                    ]
                ],
                widths,
            )
        )
    if "agenda" in selected:
        heading("Daily agenda")
        widths = [3266, 3489, 3055]
        rows = [table_row(("Time", "Activity", "Location"), widths, header=True)]
        last = None
        for event in book["agenda"]:
            if event["day"] != last:
                last = event["day"]
                rows.append(
                    table_row(
                        (long_date_label(last),),
                        widths,
                        day=True,
                    )
                )
            moment = event["kind"] == "Note"
            timing = (
                event["start"] if moment else f"{event['start']}–{event['end']}"
            ) + (
                f"\n{date_label(event['end_day'])}"
                if event["end_day"] != event["day"]
                else ""
            )
            detail = (
                event["title"]
                + f"\n{event['kind']}, {event['status']}"
                + (f"\n{event['notes']}" if event.get("notes") else "")
            )
            rows.append(table_row((timing, detail, event.get("location", "")), widths))
        body.append(
            table(rows, widths) if book["agenda"] else paragraph("No agenda items.")
        )
    if "preparation" in selected:
        heading("Preparation notes")
        body.append(
            paragraph(book.get("description") or "No preparation notes entered.")
        )
    section = '<w:sectPr><w:headerReference w:type="default" r:id="rId2"/><w:footerReference w:type="default" r:id="rId3"/><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1008" w:right="1170" w:bottom="720" w:left="1260" w:header="360" w:footer="360" w:gutter="0"/></w:sectPr>'
    document = f'{XML}<w:document xmlns:w="{W}" xmlns:r="{R}"><w:body>{"".join(body)}{section}</w:body></w:document>'

    def style(id, name, size, bold=False, after=120):
        return (
            f'<w:style w:type="paragraph" w:styleId="{id}"'
            + (' w:default="1"' if id == "Normal" else "")
            + f'><w:name w:val="{name}"/><w:pPr><w:spacing w:after="{after}" w:line="276" w:lineRule="auto"/></w:pPr><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial"/><w:sz w:val="{size}"/>'
            + ("<w:b/>" if bold else "")
            + "</w:rPr></w:style>"
        )

    styles = (
        f'{XML}<w:styles xmlns:w="{W}">'
        + style("Normal", "Normal", 24)
        + style("Title", "Title", 30, True)
        + style("Heading1", "heading 1", 30, True)
        + style("Heading2", "heading 2", 24, True)
        + style("TableText", "Table text", 22, False, 0)
        + "</w:styles>"
    )
    types = (
        f'{XML}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        + "".join(
            f'<Override PartName="/word/{part}.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.{kind}+xml"/>'
            for part, kind in [
                ("document", "document.main"),
                ("styles", "styles"),
                ("header1", "header"),
                ("footer1", "footer"),
            ]
        )
        + "</Types>"
    )
    rels = f'{XML}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{R}/officeDocument" Target="word/document.xml"/></Relationships>'
    word_rels = (
        f'{XML}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{i}" Type="{R}/{kind}" Target="{file}.xml"/>'
            for i, kind, file in [
                (1, "styles", "styles"),
                (2, "header", "header1"),
                (3, "footer", "footer1"),
            ]
        )
        + "</Relationships>"
    )
    result = BytesIO()
    with ZipFile(result, "w", ZIP_DEFLATED) as z:
        for path, content in {
            "[Content_Types].xml": types,
            "_rels/.rels": rels,
            "word/document.xml": document,
            "word/styles.xml": styles,
            "word/_rels/document.xml.rels": word_rels,
            "word/header1.xml": f'{XML}<w:hdr xmlns:w="{W}">{paragraph("WAYPOINT  "+book.get("trip_reference",""))}</w:hdr>',
            "word/footer1.xml": f'{XML}<w:ftr xmlns:w="{W}">{paragraph(book["title"])}</w:ftr>',
        }.items():
            z.writestr(path, content)
    return result.getvalue()
