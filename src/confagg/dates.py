"""Find dates and date ranges in free text.

The parser is generic: it does not know any site. It finds expressions such as

    9–12 September 2025        5 January – 10 March 2026     October 11-16, 2026
    October 11 (Sunday) - 16 (Friday), 2026                  April 1 - May 31
    3rd August 2026            Sept. 9, 2025                 2025-09-09     2026/10/9

A year can be missing ("April 1 - May 31"). The caller then supplies a year with
`DateMention.resolve`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

_MON = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?"
    r"|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
)
_DAY = r"(?:[0-3]?\d)(?:st|nd|rd|th)?(?:\s*\([A-Za-z]{2,9}\.?\))?"
_YEAR = r"(?:19|20)\d\d"
_DASH = r"\s*(?:[-–—~]|to|until|till)\s*"
_SEP = r"(?:,?\s+|\s*,\s*)"

# Named groups: d1 m1 y1 d2 m2 y2. Order matters: longer forms first.
_PATTERNS = [
    # 5 January 2026 – 10 March 2026 / 5 January – 10 March 2026
    rf"(?P<d1>{_DAY})\s+(?P<m1>{_MON})(?:{_SEP}(?P<y1>{_YEAR}))?{_DASH}"
    rf"(?P<d2>{_DAY})\s+(?P<m2>{_MON})(?:{_SEP}(?P<y2>{_YEAR}))?",
    # 9–12 September 2025
    rf"(?P<d1>{_DAY}){_DASH}(?P<d2>{_DAY})\s+(?P<m2>{_MON})(?:{_SEP}(?P<y2>{_YEAR}))?",
    # April 1, 2026 - May 31, 2026 / April 1 - May 31
    rf"(?P<m1>{_MON})\s*(?P<d1>{_DAY})(?:{_SEP}(?P<y1>{_YEAR}))?{_DASH}"
    rf"(?P<m2>{_MON})\s*(?P<d2>{_DAY})(?:{_SEP}(?P<y2>{_YEAR}))?",
    # October 11-16, 2026 / October 11 (Sunday) - 16 (Friday), 2026
    rf"(?P<m1>{_MON})\s*(?P<d1>{_DAY}){_DASH}(?P<d2>{_DAY})(?:{_SEP}(?P<y2>{_YEAR}))?",
    # 2025-09-09 / 2026/10/9
    r"(?P<iy>(?:19|20)\d\d)[-/](?P<im>[01]?\d)[-/](?P<id>[0-3]?\d)\b",
    # 3rd August 2026 / 1 Feb
    rf"(?P<d1>{_DAY})(?:\s+of)?\s+(?P<m1>{_MON})(?:{_SEP}(?P<y1>{_YEAR}))?",
    # September 9, 2025 / Sept. 9
    rf"(?P<m1>{_MON})\s*(?P<d1>{_DAY})(?:{_SEP}(?P<y1>{_YEAR}))?",
]
_REGEXES = [re.compile(rf"(?<![\w/-]){p}(?![\w])", re.IGNORECASE) for p in _PATTERNS]


def _month(token: str | None) -> int | None:
    if not token:
        return None
    return MONTHS.get(token.strip(".").lower()[:3])


def _day(token: str | None) -> int | None:
    if not token:
        return None
    m = re.match(r"\d+", token)
    return int(m.group()) if m else None


@dataclass(frozen=True)
class DateMention:
    """A date or range found in text. Year fields can be None."""

    text: str
    pos: int
    m1: int
    d1: int
    y1: int | None
    m2: int | None = None
    d2: int | None = None
    y2: int | None = None

    @property
    def is_range(self) -> bool:
        return self.d2 is not None

    @property
    def has_year(self) -> bool:
        return self.y1 is not None or self.y2 is not None

    def resolve(self, default_year: int | None = None) -> tuple[date, date] | None:
        """Return (start, end). Use `default_year` if the text has no year."""
        y2 = self.y2 or self.y1 or default_year
        if y2 is None:
            return None
        m2 = self.m2 or self.m1
        d2 = self.d2 or self.d1
        y1 = self.y1 or y2
        # "20 December – 5 January 2027": the start is in the previous year.
        if self.y1 is None and self.is_range and (self.m1, self.d1) > (m2, d2):
            y1 = y2 - 1
        try:
            start = date(y1, self.m1, self.d1)
            end = date(y2, m2, d2)
        except ValueError:
            return None
        if end < start:
            return None
        return start, end


def find_dates(text: str) -> list[DateMention]:
    """Return all date mentions in `text`, without overlaps, in text order."""
    taken: list[tuple[int, int]] = []
    found: list[DateMention] = []
    for rx in _REGEXES:
        for m in rx.finditer(text):
            s, e = m.span()
            if any(s < te and ts < e for ts, te in taken):
                continue
            mention = _build(m)
            if mention is None:
                continue
            taken.append((s, e))
            found.append(mention)
    found.sort(key=lambda d: d.pos)
    return found


def _build(m: re.Match[str]) -> DateMention | None:
    g = m.groupdict()
    if g.get("iy"):
        y, mo, d = int(g["iy"]), int(g["im"]), int(g["id"])
        if not (1 <= mo <= 12 and 1 <= d <= 31):
            return None
        return DateMention(m.group(), m.start(), mo, d, y)
    d1 = _day(g.get("d1"))
    d2 = _day(g.get("d2"))
    m1 = _month(g.get("m1"))
    m2 = _month(g.get("m2"))
    y1 = int(g["y1"]) if g.get("y1") else None
    y2 = int(g["y2"]) if g.get("y2") else None
    if m1 is None:  # "9–12 September": both days share the second month
        m1 = m2
    if m1 is None or d1 is None or not 1 <= d1 <= 31:
        return None
    if d2 is not None and not 1 <= d2 <= 31:
        return None
    if d2 is not None and m2 is None:
        m2 = m1
    return DateMention(m.group(), m.start(), m1, d1, y1, m2, d2, y2)
