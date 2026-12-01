"""Extract event dates and abstract deadlines from web pages.

The order is: structured data (JSON-LD, linked iCal files) first, generic text
heuristics last. Nothing in this module is specific to one website.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from confagg.dates import DateMention, find_dates
from confagg.http import FetcherProtocol

log = logging.getLogger(__name__)

MAX_EVENT_DAYS = 14
MAX_DEADLINE_LEAD_DAYS = 420

_BLOCK_TAGS = {
    "p", "div", "li", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6", "dt", "dd",
    "table", "section", "article", "header", "footer", "ul", "ol", "dl", "br", "hr",
    "blockquote", "pre", "main", "aside", "figcaption", "caption", "option",
}  # fmt: skip

# Keywords that point to an abstract deadline.
_ABSTRACT_KW = re.compile(r"\babstract|\bcall for (papers|contributions)|\bcontributions?\b", re.I)
_DEADLINE_KW = re.compile(
    r"\bdeadline|\bsubmi(ssion|t)|\bclos(e|es|ed|ing)\b|\bdue\b|\buntil\b|\bby\b", re.I
)
_EXTENDED_KW = re.compile(r"\bextend", re.I)
_DEADLINE_EXCLUDE = re.compile(
    r"full[- ]paper|manuscript|regist|notification|accept|nominat|visa|\bforms?\b|grant"
    r"|award|prize|payment|hotel|accommodation|post[- ]deadline|\blate\b|\bearly\b|financial"
    r"|travel|support|camera|proceedings|\bopen(s|ing)?\b(?!\s+until)|\bstart",
    re.I,
)
# Keywords that point to the event dates.
_EVENT_KW = re.compile(
    r"conference|symposium|workshop|meeting|congress|\bheld\b|take[s]? place|\bperiod\b"
    r"|\bdates?\b|\bvenue\b|\bwelcome\b|technical meeting",
    re.I,
)
_EVENT_EXCLUDE = re.compile(
    r"submi|abstract|deadline|regist|nominat|notification|\btour\b|dinner|banquet|reception"
    r"|\bvisa\b|paper|\bschool\b|\bcourse\b|webinar|payment|prize|award|booking",
    re.I,
)
_START_LABEL = re.compile(r"^\s*(start(\s*date)?|begins?|from|opening)\s*:?\s*$", re.I)
_END_LABEL = re.compile(r"^\s*(end(\s*date)?|ends?|to|until|closing)\s*:?\s*$", re.I)
_SENTENCE_SPLIT = re.compile(r"(?<=[.;!?])\s+(?=[A-Z])")
_SUBPAGE_LINK = re.compile(
    r"important[\s_-]*dates|key[\s_-]*dates|deadlines?|call[\s_-]*for[\s_-]*(abstracts|papers)"
    r"|abstract[\s_-]*submission|^\s*(abstracts?|dates)\s*$",
    re.I,
)
_SUBPAGE_PATH = re.compile(
    r"/(abstracts?|dates|important[_-]?dates|deadlines?|call[_-]?for[_-]?\w+)(/|\.html?)?$", re.I
)


@dataclass
class Extracted:
    """Result of extraction from one page (or one page plus its sub-pages)."""

    url: str
    title: str | None = None
    start: date | None = None
    end: date | None = None
    location: str | None = None
    abstract_deadline: date | None = None
    methods: dict[str, str] = field(default_factory=dict)  # field -> jsonld | ics | text
    warnings: list[str] = field(default_factory=list)
    text_head: str = ""  # start of the page text, to check that the page is the right series
    links: list[tuple[str, str]] = field(default_factory=list)  # (url, link text)

    def merge_missing(self, other: Extracted) -> None:
        """Copy fields that are empty here from `other`."""
        for name in ("start", "end", "location", "abstract_deadline", "title"):
            if getattr(self, name) is None and getattr(other, name) is not None:
                setattr(self, name, getattr(other, name))
                if name in other.methods:
                    self.methods[name] = other.methods[name]
        self.warnings.extend(other.warnings)


# --------------------------------------------------------------------------- HTML helpers


def soup_of(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def page_title(soup: BeautifulSoup) -> str | None:
    og = soup.find("meta", attrs={"property": "og:title"})
    if isinstance(og, Tag) and og.get("content"):
        return " ".join(str(og["content"]).split())
    if soup.title and soup.title.string:
        return " ".join(soup.title.string.split())
    h1 = soup.find("h1")
    if h1:
        return " ".join(h1.get_text(" ").split())
    return None


def html_to_lines(html_or_soup: str | BeautifulSoup) -> list[str]:
    """Convert HTML to text lines. Block elements and table cells become lines."""
    soup = soup_of(html_or_soup) if isinstance(html_or_soup, str) else html_or_soup
    soup = soup_of(str(soup))  # work on a copy
    for tag in soup(["script", "style", "noscript", "svg", "template"]):
        tag.decompose()
    for tag in soup.find_all(True):
        if tag.name in _BLOCK_TAGS:
            tag.insert_before("\n")
            tag.insert_after("\n")
    text = soup.get_text("")
    lines = []
    for raw in text.split("\n"):
        line = " ".join(raw.replace("\xa0", " ").split())
        if line:
            lines.append(line)
    return lines


def page_links(soup: BeautifulSoup, base_url: str) -> list[tuple[str, str]]:
    """Return (absolute url, link text) for all links."""
    out = []
    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        if href.startswith(("mailto:", "javascript:", "#", "tel:")):
            continue
        url = urljoin(base_url, href).split("#")[0]
        text = " ".join(a.get_text(" ").split()) or str(a.get("title", ""))
        out.append((url, text))
    return out


def same_site(a: str, b: str) -> bool:
    ha = urlparse(a).netloc.lower().removeprefix("www.")
    hb = urlparse(b).netloc.lower().removeprefix("www.")
    return ha == hb


# --------------------------------------------------------------------------- structured data


def _to_date(value: Any, is_end: bool = False) -> date | None:
    if isinstance(value, str) and re.match(r"\d{4}-\d{2}-\d{2}T\d", value):
        with contextlib.suppress(ValueError):
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if isinstance(value, datetime):
        return _utc_to_local_day(value, is_end)
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", value)
        if m:
            try:
                return date(int(m[1]), int(m[2]), int(m[3]))
            except ValueError:
                return None
    return None


def _utc_to_local_day(dt: datetime, is_end: bool) -> date:
    """Guess the local day of a time that is given in UTC.

    Sites often store local midnight as UTC: 00:00 in Dublin is "23:00Z" the day
    before. A start late in the UTC day, or an end early in it, belongs to the
    neighbouring local day.
    """
    if dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        return dt.date()  # local time is given: trust it
    utc = dt.astimezone(UTC)
    if not is_end and utc.hour >= 14:
        return utc.date() + timedelta(days=1)
    if is_end and utc.hour <= 8:
        return utc.date() - timedelta(days=1)
    return utc.date()


def _walk_jsonld(node: Any):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk_jsonld(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk_jsonld(v)


def extract_jsonld(soup: BeautifulSoup, url: str) -> Extracted | None:
    """Read schema.org Event data from JSON-LD scripts or microdata."""
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(script.string or "")
        except ValueError:
            continue
        for node in _walk_jsonld(data):
            types = node.get("@type", [])
            types = types if isinstance(types, list) else [types]
            if not any("Event" in str(t) for t in types):
                continue
            start = _to_date(node.get("startDate"))
            if start is None:
                continue
            end = _to_date(node.get("endDate"), is_end=True) or start
            loc = node.get("location")
            location = None
            if isinstance(loc, dict):
                location = loc.get("name") or None
                addr = loc.get("address")
                if isinstance(addr, dict):
                    parts = [addr.get("addressLocality"), addr.get("addressCountry")]
                    city = ", ".join(str(p) for p in parts if isinstance(p, str) and p)
                    location = ", ".join(x for x in (location, city) if x) or None
            elif isinstance(loc, str):
                location = loc
            ex = Extracted(url=url, title=node.get("name"), start=start, end=end, location=location)
            ex.methods = {"start": "jsonld", "end": "jsonld"}
            if location:
                ex.methods["location"] = "jsonld"
            return ex
    # Microdata
    sd = soup.find(None, {"itemprop": "startDate"})
    if isinstance(sd, Tag):
        start = _to_date(sd.get("content") or sd.get("datetime") or sd.get_text())
        ed = soup.find(None, {"itemprop": "endDate"})
        end = None
        if isinstance(ed, Tag):
            end = _to_date(ed.get("content") or ed.get("datetime") or ed.get_text(), is_end=True)
        if start:
            ex = Extracted(url=url, start=start, end=end or start)
            ex.methods = {"start": "jsonld", "end": "jsonld"}
            return ex
    return None


def extract_ics(
    soup: BeautifulSoup, url: str, fetcher: FetcherProtocol, title_check=None
) -> Extracted | None:
    """Follow a linked .ics file and read the event from it."""
    from icalendar import Calendar

    for link, text in page_links(soup, url):
        path = urlparse(link).path.lower()
        is_ics = (
            path.endswith(".ics") or "ical" in link.lower() or re.search(r"\bics\b", text, re.I)
        )
        if not is_ics:
            continue
        page = fetcher.get(link)
        if page is None or not page.ok or "BEGIN:VCALENDAR" not in page.text:
            continue
        try:
            cal = Calendar.from_ical(page.text)
        except Exception:  # noqa: BLE001 - malformed calendars are common
            continue
        for ev in cal.walk("VEVENT"):
            summary = str(ev.get("SUMMARY", ""))
            if title_check and not title_check(summary):
                continue
            dtstart = ev.get("DTSTART")
            if dtstart is None:
                continue
            start = _to_date(dtstart.dt)
            dtend = ev.get("DTEND")
            end = _to_date(dtend.dt) if dtend is not None else start
            # All-day DTEND is exclusive.
            if dtend is not None and type(dtend.dt) is date and end and start and end > start:
                end = end - timedelta(days=1)
            if start is None:
                continue
            loc = str(ev.get("LOCATION", "")).strip() or None
            ex = Extracted(url=url, title=summary or None, start=start, end=end, location=loc)
            ex.methods = {"start": "ics", "end": "ics"}
            if loc:
                ex.methods["location"] = "ics"
            return ex
    return None


# --------------------------------------------------------------------------- text heuristics


@dataclass
class _Candidate:
    mention: DateMention
    context: str
    line_no: int
    label: str = ""  # own text, or the line just before when the date stands alone


def _own_text(sentence: str, mentions: list[DateMention]) -> str:
    out = sentence
    for m in mentions:
        out = out.replace(m.text, " ")
    return " ".join(out.split())


def _has_keyword(text: str) -> bool:
    """True if `text` says by itself what the date is (weak words like 'until' do not)."""
    return bool(
        _ABSTRACT_KW.search(text)
        or _EVENT_KW.search(text)
        or _DEADLINE_EXCLUDE.search(text)
        or _EVENT_EXCLUDE.search(text)
        or _START_LABEL.match(text)
        or _END_LABEL.match(text)
    )


def _label_context(lines: list[str], i: int, max_back: int = 3) -> str:
    """Text of up to `max_back` previous lines, stopping at a line with a date."""
    parts: list[str] = []
    for j in range(i - 1, max(-1, i - 1 - max_back), -1):
        if find_dates(lines[j]):
            break
        parts.insert(0, lines[j])
    return " ".join(parts)


_NUMERIC_STAMP = re.compile(
    r"^\s*((19|20)\d\d[/.-]\d{1,2}[/.-]\d{1,2}|\d{1,2}[/.]\d{1,2}[/.](19|20)\d\d)"
)


def _news_stamp_lines(lines: list[str]) -> set[int]:
    """Lines that start with a numeric date in a "What's new" list.

    Three or more such lines are a news list: the dates are publication dates,
    not deadlines or event dates.
    """
    hits = {i for i, line in enumerate(lines) if _NUMERIC_STAMP.match(line)}
    return hits if len(hits) >= 3 else set()


def _candidates(lines: list[str]) -> list[_Candidate]:
    out: list[_Candidate] = []
    stamps = _news_stamp_lines(lines)
    for i, line in enumerate(lines):
        if i in stamps or not find_dates(line):
            continue
        for sentence in _SENTENCE_SPLIT.split(line):
            mentions = find_dates(sentence)
            if not mentions:
                continue
            own = _own_text(sentence, mentions)
            if _has_keyword(own):
                ctx = label = own
            else:
                # A table or list: the label is in the previous line or cell.
                ctx = (_label_context(lines, i) + " " + own).strip()
                label = own if own.strip(" ,.:;()") else (lines[i - 1] if i else "")
            for m in mentions:
                out.append(_Candidate(m, ctx, i, label))
    return out


def _deadline_score(ctx: str, abstract_page: bool) -> float:
    score = 0.0
    if _ABSTRACT_KW.search(ctx) or abstract_page:
        score += 4
    if _DEADLINE_KW.search(ctx):
        score += 2
    if _EXTENDED_KW.search(ctx):
        score += 1
    if _DEADLINE_EXCLUDE.search(ctx):
        score -= 6
    return score


def _event_from_text(
    lines: list[str], cands: list[_Candidate], title: str | None, expected_year: int | None
) -> tuple[date, date] | None:
    n = max(len(lines), 1)
    scored: list[tuple[float, date, date]] = []
    counts: dict[tuple[date, date], int] = {}
    resolved: list[tuple[_Candidate, date, date]] = []
    for c in cands:
        if not c.mention.is_range:
            continue
        rng = c.mention.resolve(None if c.mention.has_year else expected_year)
        if rng is None:
            continue
        start, end = rng
        if not 0 <= (end - start).days <= MAX_EVENT_DAYS:
            continue
        resolved.append((c, start, end))
        counts[(start, end)] = counts.get((start, end), 0) + 1
    first_line = min((c.line_no for c, _, _ in resolved), default=-1)
    for c, start, end in resolved:
        score = 1.0
        if c.line_no == first_line:
            score += 1  # the first date range on a page is usually the event
        if _EVENT_KW.search(c.context):
            score += 3
        if _EVENT_EXCLUDE.search(c.context):
            score -= 6
        if c.line_no < max(8, n * 0.15):
            score += 2
        score += min(counts[(start, end)] - 1, 3)
        if expected_year and start.year == expected_year:
            score += 2
        if not c.mention.has_year:
            score -= 1
        scored.append((score, start, end))
    # Single dates labelled "Start" / "End".
    starts = [c for c in cands if not c.mention.is_range and _START_LABEL.match(c.label)]
    ends = [c for c in cands if not c.mention.is_range and _END_LABEL.match(c.label)]
    if starts and ends:
        s = starts[0].mention.resolve(expected_year)
        e = ends[0].mention.resolve(expected_year)
        if s and e and 0 <= (e[0] - s[0]).days <= MAX_EVENT_DAYS:
            scored.append((6.0, s[0], e[0]))
    if title:
        for m in find_dates(title):
            rng = m.resolve(expected_year)
            if rng and m.is_range and 0 <= (rng[1] - rng[0]).days <= MAX_EVENT_DAYS:
                scored.append((7.0, rng[0], rng[1]))
    scored = [s for s in scored if s[0] >= 3]
    if not scored:
        return None
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    return scored[0][1], scored[0][2]


def _resolve_deadline(m: DateMention, event_start: date | None, year: int | None) -> date | None:
    """Resolve a deadline. A range gives its end date ("April 1 - May 31")."""
    if m.has_year:
        rng = m.resolve()
        return rng[1] if rng else None
    if event_start is not None:
        for y in (event_start.year, event_start.year - 1):
            rng = m.resolve(y)
            if rng and rng[1] < event_start:
                return rng[1]
        return None
    if year is not None:
        rng = m.resolve(year)
        return rng[1] if rng else None
    return None


def _deadline_from_text(
    cands: list[_Candidate],
    event_start: date | None,
    expected_year: int | None,
    abstract_page: bool,
) -> date | None:
    scored: list[tuple[float, date]] = []
    for c in cands:
        score = _deadline_score(c.context, abstract_page)
        if score < 4:
            continue
        d = _resolve_deadline(c.mention, event_start, expected_year)
        if d is None:
            continue
        if event_start is not None and not _deadline_plausible(d, event_start):
            continue
        if not c.mention.has_year:
            score -= 0.5  # "7 December" in a side remark is weaker than "6 December 2026"
        scored.append((score, d))
    if not scored:
        return None
    # A date that the page repeats is more likely the real deadline.
    counts: dict[date, int] = {}
    for _, d in scored:
        counts[d] = counts.get(d, 0) + 1
    best = max(scored, key=lambda sd: (sd[0] + min(counts[sd[1]] - 1, 3) * 0.5, sd[1]))
    return best[1]


def _deadline_plausible(deadline: date, start: date) -> bool:
    return deadline < start and (start - deadline).days <= MAX_DEADLINE_LEAD_DAYS


def extract_text(
    lines: list[str],
    url: str,
    title: str | None = None,
    expected_year: int | None = None,
    known_start: date | None = None,
    abstract_page: bool = False,
) -> Extracted:
    """Find event dates and abstract deadline in text lines."""
    cands = _candidates(lines)
    ex = Extracted(url=url, title=title)
    start = known_start
    if known_start is None:
        rng = _event_from_text(lines, cands, title, expected_year)
        if rng:
            ex.start, ex.end = rng
            ex.methods.update(start="text", end="text")
            start = ex.start
    dl = _deadline_from_text(cands, start, expected_year, abstract_page)
    if dl:
        ex.abstract_deadline = dl
        ex.methods["abstract_deadline"] = "text"
    return ex


# --------------------------------------------------------------------------- full pipeline


def extract_page(
    url: str,
    fetcher: FetcherProtocol,
    expected_year: int | None = None,
    title_check=None,
    follow_subpages: bool = True,
) -> Extracted | None:
    """Fetch `url` and extract dates. Also read linked 'important dates' pages."""
    page = fetcher.get(url)
    if page is None or not page.ok:
        return None
    soup = soup_of(page.text)
    title = page_title(soup)
    lines = html_to_lines(soup)

    result = Extracted(url=page.url, title=title)
    result.text_head = " ".join(lines)[:6000]
    result.links = page_links(soup, page.url)
    for structured in (
        extract_jsonld(soup, page.url),
        extract_ics(soup, page.url, fetcher, title_check),
    ):
        if structured is not None:
            structured.title = title or structured.title
            result.merge_missing(structured)

    text = extract_text(lines, page.url, title, expected_year, known_start=result.start)
    result.merge_missing(text)

    if follow_subpages and result.abstract_deadline is None:
        for link, text_ in result.links:
            if not same_site(link, page.url) or link.rstrip("/") == page.url.rstrip("/"):
                continue
            if not (_SUBPAGE_LINK.search(text_) or _SUBPAGE_PATH.search(urlparse(link).path)):
                continue
            sub = fetcher.get(link)
            if sub is None or not sub.ok:
                continue
            sub_lines = html_to_lines(sub.text)
            sub_ex = extract_text(
                sub_lines,
                sub.url,
                None,
                expected_year or (result.start.year if result.start else None),
                known_start=result.start,
                abstract_page="abstract" in link.lower(),
            )
            result.merge_missing(sub_ex)
            if result.abstract_deadline is not None:
                break
    return result


def validate(ex: Extracted, expected_year: int | None = None) -> Extracted:
    """Drop values that make no sense. Record a warning for each one."""
    if ex.start and ex.end and (ex.end < ex.start or (ex.end - ex.start).days > MAX_EVENT_DAYS):
        ex.warnings.append(f"{ex.url}: rejected event dates {ex.start}..{ex.end}")
        ex.start = ex.end = None
    if ex.start and not ex.end:
        ex.end = ex.start
    if ex.start and expected_year and abs(ex.start.year - expected_year) > 1:
        ex.warnings.append(f"{ex.url}: event year {ex.start.year} far from {expected_year}")
        ex.start = ex.end = None
    if (
        ex.abstract_deadline
        and ex.start
        and not _deadline_plausible(ex.abstract_deadline, ex.start)
    ):
        ex.warnings.append(f"{ex.url}: rejected deadline {ex.abstract_deadline}")
        ex.abstract_deadline = None
    return ex
