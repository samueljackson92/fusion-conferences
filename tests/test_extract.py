"""Extraction on synthetic pages. Each page copies a layout seen on a real site."""

from datetime import date

from confagg.extract import extract_page, extract_text, html_to_lines, validate
from tests.helpers import FakeFetcher, html_page


def _extract(html: str, year: int | None = None, pages: dict | None = None):
    url = "https://conf.example.org/"
    fetcher = FakeFetcher({url: html, **(pages or {})})
    ex = extract_page(url, fetcher, year)
    assert ex is not None
    return validate(ex, year)


def test_header_range_and_important_dates_subpage():
    # Layout of soft2026.org: dates in the header, deadlines on a linked page.
    home = html_page(
        "SOFT 2026 - 34th Symposium on Fusion Technology",
        "<nav><a href='/important-dates'>Important dates</a></nav>"
        "<h1>34th Symposium on Fusion Technology</h1>"
        "<p>Aix-en-Provence, France • From September 21 to 25, 2026</p>",
    )
    dates = html_page(
        "Important dates",
        "<h2>Abstract Submission</h2><p>5 January – 10 March 2026</p>"
        "<h2>Acceptance of abstract</h2><p>1 May 2026</p>"
        "<h2>Early Registration</h2><p>4 May-28 June 2026</p>"
        "<h2>Full paper submission</h2><p>28 Sept. – 16 Nov. 2026</p>",
    )
    ex = _extract(home, 2026, {"https://conf.example.org/important-dates": dates})
    assert (ex.start, ex.end) == (date(2026, 9, 21), date(2026, 9, 25))
    assert ex.abstract_deadline == date(2026, 3, 10)


def test_table_without_years_and_post_deadline():
    # Layout of the AAPPS-DPP "Important dates" table.
    body = (
        "<table>"
        "<tr><td>4</td><td>Nomination of U30 and U40</td><td>March 1 - May 31, 2026</td></tr>"
        "<tr><td>5</td><td>Submission of contributed abstracts</td>"
        "<td><a href='x'>https://abstracts.example.org</a></td>"
        "<td>April 1 - May 31</td><td>Post-deadline accepted until Aug.31</td></tr>"
        "<tr><td>12</td><td>Conference Period</td><td>October 11 (Sunday) - 16 (Friday), 2026</td></tr>"
        "</table>"
    )
    ex = _extract(html_page("DPP2026 AAPPS-DPP", body), 2026)
    assert (ex.start, ex.end) == (date(2026, 10, 11), date(2026, 10, 16))
    assert ex.abstract_deadline == date(2026, 5, 31)


def test_news_list_dates_are_ignored():
    body = "<h1>AAPPS-DPP2026</h1><p>October 11-16, 2026, Busan</p>" + "".join(
        f"<p>2026/{m}/1</p><p>Abstract submission site will be closed soon.</p>" for m in (5, 6, 7)
    )
    ex = _extract(html_page("DPP2026", body), 2026)
    assert ex.abstract_deadline is None
    assert ex.start == date(2026, 10, 11)


def test_venue_hotel_does_not_hide_event_dates():
    body = (
        "<h1>AAPPS-DPP2024</h1>"
        + "<p>menu</p>" * 60
        + ("<p>November 3-8, 2024, Grand Swiss-Bel Hotel, Malacca, Malaysia</p>")
    )
    ex = _extract(html_page("DPP2024", body), 2024)
    assert (ex.start, ex.end) == (date(2024, 11, 3), date(2024, 11, 8))


def test_visa_sentence_is_not_the_deadline():
    # Indico description of PPC-SOFE 2027.
    lines = html_to_lines(
        "<table><tr><td>Abstract submission</td><td>Open until 1 February 2027. "
        "Early acceptance for visa applications by 20 December 2026.</td></tr></table>"
    )
    ex = extract_text(lines, "u", known_start=date(2027, 6, 19))
    assert ex.abstract_deadline == date(2027, 2, 1)


def test_iaea_key_deadlines_paragraphs():
    lines = html_to_lines(
        "<p><strong>30 May 2025 </strong>Deadline for submission of abstracts through IAEA-INDICO.</p>"
        "<p><strong>15 July 2025</strong> Deadline for submission of Participation Form (Form A). "
        "Notification of acceptance of abstracts.</p>"
    )
    ex = extract_text(lines, "u", known_start=date(2025, 9, 9))
    assert ex.abstract_deadline == date(2025, 5, 30)


def test_repeated_deadline_wins_over_time_zone_remark():
    # Layout of icddps.org/abstracts.
    lines = [
        "Abstracts for oral and poster presentations are due by 6 December 2026.",
        "Deadline for oral and poster abstracts",
        "6 December 2026, 23:59 AoE (UTC−12)",
        "Deadlines are Anywhere on Earth: 6 December 2026, 23:59 AoE is 7 December, 20:59 in Korea.",
    ]
    ex = extract_text(lines, "u", known_start=date(2027, 4, 5))
    assert ex.abstract_deadline == date(2026, 12, 6)


def test_start_end_labels_and_ics():
    body = (
        "<h1>7th International Conference on Data-Driven Plasma Science</h1>"
        "<dl><dt>Start</dt><dd>3rd August 2026</dd><dt>End</dt><dd>7th August 2026</dd></dl>"
    )
    ex = _extract(html_page("ICDDPS-7", body), 2026)
    assert (ex.start, ex.end) == (date(2026, 8, 3), date(2026, 8, 7))

    ics = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nSUMMARY:ICDDPS-7\r\n"
        "DTSTART;VALUE=DATE:20260803\r\nDTEND;VALUE=DATE:20260808\r\n"
        "LOCATION:Kiel University\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    page = html_page("ICDDPS-7", "<a href='/event.ics'>Save to calendar (ICS)</a>")
    ex = _extract(page, 2026, {"https://conf.example.org/event.ics": ics})
    assert (ex.start, ex.end, ex.location) == (
        date(2026, 8, 3),
        date(2026, 8, 7),
        "Kiel University",
    )
    assert ex.methods["start"] == "ics"


def test_jsonld_utc_midnight_is_local_day():
    # fourwaves stores 00:00 Dublin time as 23:00Z the day before.
    page = html_page(
        "33rd Symposium on Fusion Technology",
        '<script type="application/ld+json">{"@type": "Event", "name": "SOFT 2024",'
        '"startDate": "2024-09-21T23:00:00Z", "endDate": "2024-09-27T22:30:00Z"}</script>',
    )
    ex = _extract(page, 2024)
    assert (ex.start, ex.end) == (date(2024, 9, 22), date(2024, 9, 27))
    assert ex.methods["start"] == "jsonld"


def test_validation_rejects_nonsense():
    from confagg.extract import Extracted

    ex = validate(
        Extracted(
            url="u",
            start=date(2026, 5, 1),
            end=date(2026, 8, 1),
            abstract_deadline=date(2026, 1, 1),
        ),
        2026,
    )
    assert ex.start is None and ex.end is None and ex.warnings
    ex = validate(
        Extracted(
            url="u",
            start=date(2026, 5, 1),
            end=date(2026, 5, 3),
            abstract_deadline=date(2026, 6, 1),
        )
    )
    assert ex.abstract_deadline is None
    ex = validate(Extracted(url="u", start=date(2031, 5, 1), end=date(2031, 5, 3)), 2026)
    assert ex.start is None
