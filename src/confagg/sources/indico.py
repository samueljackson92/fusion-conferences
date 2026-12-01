"""Indico source: uses the public Indico HTTP export API.

Works with any Indico server (conferences.iaea.org, indico.global, indico.cern.ch...).
Options in conferences.yaml:

    - type: indico
      servers: [https://conferences.iaea.org]   # one or more servers
      search: ["Fusion Data Processing"]          # title search terms
      categories: [1]                             # category ids to list (optional)
      event_ids: [346, 393]                       # known events (optional)
      years_back: 12                              # history window for categories
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

from confagg.extract import extract_text, html_to_lines
from confagg.models import Edition, Series, SourceConfig
from confagg.sources.base import Context, SourceResult, edition_number, register

log = logging.getLogger(__name__)

INDICO_EVENT_URL = re.compile(r"^(https?://[^/]+(?:/[^/]+)*?)/(?:event|e)/(\d+)/?")


def _local_date(d: dict | None, tz_name: str | None) -> date | None:
    """Indico exports times in the server zone. Convert to the event's own zone."""
    if not d or "date" not in d:
        return None
    try:
        t = d.get("time", "00:00:00").split(".")[0]
        dt = datetime.fromisoformat(f"{d['date']}T{t}").replace(tzinfo=ZoneInfo(d.get("tz", "UTC")))
        if tz_name:
            dt = dt.astimezone(ZoneInfo(tz_name))
        return dt.date()
    except (ValueError, KeyError):
        return date.fromisoformat(d["date"])


def _location(ev: dict) -> str | None:
    loc = " ".join(str(ev.get("location") or "").split())
    return loc or None


def fetch_event(server: str, event_id: str | int, series: Series, ctx: Context) -> Edition | None:
    """Build an Edition from one Indico event."""
    server = server.rstrip("/")
    data = ctx.fetcher.get_json(f"{server}/export/event/{event_id}.json")
    if not data or not data.get("results"):
        return None
    ev = data["results"][0]
    title = " ".join(str(ev.get("title", "")).split())
    if not series.matches(title):
        log.info("Indico event %s/%s does not match %s: %s", server, event_id, series.key, title)
        return None
    tz = ev.get("timezone")
    start = _local_date(ev.get("startDate"), tz)
    end = _local_date(ev.get("endDate"), tz)
    if start is None:
        return None
    url = ev.get("url") or f"{server}/event/{event_id}/"
    sources = {"title": "indico", "start": "indico", "end": "indico", "url": "indico"}
    location = _location(ev)
    if location:
        sources["location"] = "indico"

    # Abstract deadline: first the event description, then the call-for-abstracts page.
    deadline = None
    desc = ev.get("description") or ""
    if desc:
        ex = extract_text(html_to_lines(desc), url, known_start=start)
        deadline = ex.abstract_deadline
        if deadline is not None:
            sources["abstract_deadline"] = "text"  # free text written by the organisers
    if deadline is None:
        page = ctx.fetcher.get(url.rstrip("/") + "/abstracts/")
        if page is not None and page.ok:
            deadline = call_for_abstracts_deadline(html_to_lines(page.text), start)
            if deadline is not None:
                sources["abstract_deadline"] = "indico"  # Indico's own deadline field

    return Edition(
        series_key=series.key,
        year=start.year,
        number=edition_number(title),
        title=title,
        start=start,
        end=end,
        location=location,
        abstract_deadline=deadline,
        url=url,
        field_sources=sources,
        source_urls=[url],
        fetched_at=ctx.now,
    )


_POST_DEADLINE = re.compile(r"post[- ]?deadline", re.I)
_TIME = re.compile(r"\b(\d{1,2}):(\d{2})\b")


def call_for_abstracts_deadline(lines: list[str], start: date) -> date | None:
    """Read the "Submission deadline" field of an Indico call-for-abstracts page.

    Two cases are ignored:
    - a call for *post-deadline* papers (its deadline is not the main one);
    - a time that is not round (e.g. 11:34): an organiser closed the call by hand,
      so it is not the published deadline.
    """
    if lines and _POST_DEADLINE.search(lines[0]):  # the page title
        return None
    for i, line in enumerate(lines[:-1]):
        if line.strip().lower() != "submission deadline":
            continue
        if any(_POST_DEADLINE.search(x) for x in lines[max(0, i - 6) : i]):
            return None
        value = lines[i + 1]
        t = _TIME.search(value)
        if t and t.group(2) not in ("00", "30", "59"):
            return None
        ex = extract_text([f"Abstract submission deadline: {value}"], "", known_start=start)
        return ex.abstract_deadline
    return None


def _search(server: str, term: str, ctx: Context) -> list[tuple[str, str]]:
    data = ctx.fetcher.get_json(f"{server}/export/event/search/{quote(term)}.json")
    if not data:
        return []
    return [(str(r["id"]), str(r.get("title", ""))) for r in data.get("results", [])]


def _category(server: str, cat: int | str, ctx: Context, years_back: int) -> list[tuple[str, str]]:
    frm = (ctx.today - timedelta(days=365 * years_back)).isoformat()
    to = (ctx.today + timedelta(days=365 * 4)).isoformat()
    data = ctx.fetcher.get_json(f"{server}/export/categ/{cat}.json?from={frm}&to={to}")
    if not data:
        return []
    return [(str(r["id"]), str(r.get("title", ""))) for r in data.get("results", [])]


@register("indico")
def collect(series: Series, cfg: SourceConfig, ctx: Context) -> SourceResult:
    result = SourceResult()
    servers = cfg.option("servers") or [cfg.option("server", "https://indico.global")]
    years_back = int(cfg.option("years_back", 12))
    for server in servers:
        server = server.rstrip("/")
        found: dict[str, str] = {}  # event id -> strategy id
        for term in cfg.option("search", []) or []:
            sid = f"indico:{server}:search:{term}"
            hits = [(i, t) for i, t in _search(server, term, ctx) if series.matches(t)]
            result.strategy_hits[sid] = len(hits)
            for i, _ in hits:
                found.setdefault(i, sid)
        for cat in cfg.option("categories", []) or []:
            sid = f"indico:{server}:category:{cat}"
            hits = [(i, t) for i, t in _category(server, cat, ctx, years_back) if series.matches(t)]
            result.strategy_hits[sid] = len(hits)
            for i, _ in hits:
                found.setdefault(i, sid)
        for i in cfg.option("event_ids", []) or []:
            found.setdefault(str(i), f"indico:{server}:event:{i}")
        for event_id in sorted(found, key=int):
            edition = fetch_event(server, event_id, series, ctx)
            if edition is not None:
                result.editions.append(edition)
            else:
                result.warnings.append(
                    f"{series.key}: Indico event {server}/event/{event_id} gave no data"
                )
    return result


def indico_event_from_url(url: str) -> tuple[str, str] | None:
    """Return (server, event id) if `url` is an Indico event page."""
    m = INDICO_EVENT_URL.match(url)
    if not m:
        return None
    return m.group(1), m.group(2)
