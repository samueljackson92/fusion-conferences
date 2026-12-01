"""Project the next edition of a series from its cadence and history."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

from confagg.models import Edition, Series

_STEP = {"annual": 1, "biennial": 2, "biennial-odd": 2, "biennial-even": 2}


def _fix_parity(year: int, cadence: str) -> int:
    if cadence == "biennial-odd" and year % 2 == 0:
        return year + 1
    if cadence == "biennial-even" and year % 2 == 1:
        return year + 1
    return year


def next_expected(series: Series, editions: list[Edition], today: date) -> Edition | None:
    """Return an estimated edition, or None if a future edition is already known.

    The month is the most common month of past editions. The abstract deadline
    uses the median lead time (event start - deadline) of past editions.
    """
    step = _STEP.get(series.cadence)
    known = [e for e in editions if e.field_sources.get("start") != "estimate" and e.start]
    if step is None or not known:
        return None
    if any(not e.is_past(today) for e in known):
        return None
    last = max(known, key=lambda e: e.start or date.min)
    year = _fix_parity(max(last.year + step, today.year), series.cadence)
    month = Counter(e.start.month for e in known if e.start).most_common(1)[0][0]
    start = date(year, month, 1)
    if start < today.replace(day=1):  # this year's expected month has passed
        year = _fix_parity(year + step, series.cadence)
        start = date(year, month, 1)

    est = Edition(
        series_key=series.key,
        year=year,
        start=start,
        title=f"{series.acronym} {year} (expected)",
        field_sources={"start": "estimate", "title": "estimate"},
        note="Estimated from the cadence of the series. Dates are not announced yet.",
    )
    leads = sorted(
        (e.start - e.abstract_deadline).days for e in known if e.start and e.abstract_deadline
    )
    if leads:
        lead = leads[len(leads) // 2]
        # Use the typical day of the month, not the 1st, as the reference.
        ref = date(year, month, min(last.start.day if last.start else 15, 28))
        dl = ref - timedelta(days=lead)
        est.abstract_deadline = dl.replace(day=1)
        est.field_sources["abstract_deadline"] = "estimate"
    return est
