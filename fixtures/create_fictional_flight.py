"""Create a wholly invented civilian airline confirmation for the demo."""

from create_fictional_agendas import (
    OUT,
    NAVY,
    TEAL,
    GRAY,
    LIGHT,
    page_header,
    footer,
    text,
    rect,
    write_pdf,
)


def booking_page():
    s = page_header(
        "Maple Example Air",
        "FICTIONAL booking confirmation",
        "Not a ticket | All carrier, airport and booking details are invented",
    )
    s += (
        text(42, 615, "Booking reference: DEMO7A", 13, True)
        + text(42, 590, "Passenger: Sample Traveler", 11)
        + text(42, 566, "Status: Confirmed (demo)", 11)
    )
    for y, heading, number, dep, arr, terminal1, terminal2 in [
        (
            522,
            "Outbound flight",
            "ME 101",
            "2027-02-10 18:00 UTC | DEMO-N",
            "2027-02-11 00:00 Etc/GMT-2 | DEMO-S",
            "Terminal A | Gate 1",
            "Terminal B | Gate 2",
        ),
        (
            302,
            "Return flight",
            "ME 102",
            "2027-02-12 14:00 Etc/GMT-2 | DEMO-S",
            "2027-02-12 16:30 UTC | DEMO-N",
            "Terminal B | Gate 3",
            "Terminal A | Gate 4",
        ),
    ]:
        s += (
            rect(42, y - 170, 528, 178, LIGHT)
            + text(56, y - 14, heading, 14, True)
            + text(56, y - 40, number, 12, True, TEAL)
        )
        s += text(56, y - 68, "Departure: " + dep, 11, True) + text(
            56, y - 86, terminal1, 10, False, GRAY
        )
        s += text(56, y - 114, "Arrival: " + arr, 11, True) + text(
            56, y - 132, terminal2, 10, False, GRAY
        )
        s += text(
            56, y - 153, "All times local to the fictional endpoint.", 10, False, GRAY
        )
    return s + footer(1, 1)


if __name__ == "__main__":
    write_pdf(OUT / "faux-flight-confirmation.pdf", [booking_page()])
