from datetime import date

import pytest

from confagg.dates import find_dates


@pytest.mark.parametrize(
    ("text", "start", "end"),
    [
        ("9–12 September 2025", date(2025, 9, 9), date(2025, 9, 12)),
        ("5 January – 10 March 2026", date(2026, 1, 5), date(2026, 3, 10)),
        ("October 11-16, 2026", date(2026, 10, 11), date(2026, 10, 16)),
        ("October 11 (Sunday) - 16 (Friday), 2026", date(2026, 10, 11), date(2026, 10, 16)),
        ("3rd August 2026", date(2026, 8, 3), date(2026, 8, 3)),
        ("Sept. 9, 2025", date(2025, 9, 9), date(2025, 9, 9)),
        ("2025-09-09", date(2025, 9, 9), date(2025, 9, 9)),
        ("28 Sept. – 16 Nov. 2026", date(2026, 9, 28), date(2026, 11, 16)),
        ("11-13th June 2024", date(2024, 6, 11), date(2024, 6, 13)),
        ("From September 21 to 25, 2026", date(2026, 9, 21), date(2026, 9, 25)),
        ("Post-deadline accepted until Aug.31, 2026", date(2026, 8, 31), date(2026, 8, 31)),
        ("21 December 2026 – 5 January 2027", date(2026, 12, 21), date(2027, 1, 5)),
    ],
)
def test_formats(text, start, end):
    found = find_dates(text)
    assert len(found) == 1, found
    assert found[0].resolve() == (start, end)


def test_missing_year_uses_default():
    (m,) = find_dates("April 1 - May 31")
    assert not m.has_year
    assert m.resolve(2026) == (date(2026, 4, 1), date(2026, 5, 31))
    assert m.resolve() is None


def test_range_over_new_year_without_year():
    (m,) = find_dates("20 December – 5 January 2027")
    assert m.resolve() == (date(2026, 12, 20), date(2027, 1, 5))


def test_several_dates_in_text():
    found = find_dates("Open until 1 February 2027. Early acceptance by 20 December 2026.")
    assert [m.resolve() for m in found] == [
        (date(2027, 2, 1), date(2027, 2, 1)),
        (date(2026, 12, 20), date(2026, 12, 20)),
    ]


@pytest.mark.parametrize(
    "text", ["Form A", "May we ask", "room 12-14", "version 2.0.1", "32 March 2026"]
)
def test_no_false_dates(text):
    assert all(m.resolve(2026) is None for m in find_dates(text))
