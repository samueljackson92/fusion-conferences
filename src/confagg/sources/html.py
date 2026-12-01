"""Generic web-page source.

Discovery (find edition pages) and extraction (read dates) are separate, and
each discovery strategy is optional. Options in conferences.yaml:

    - type: html
      templates:                       # URL patterns; {year}, {yy} or {n} are replaced
        - https://soft{year}.org/
        - https://{n}.icddps.org/
      years_back: 3                    # template years: today-3 ... today+years_ahead
      years_ahead: 2
      numbers: [7, 12]                 # edition numbers for {n} templates
      hubs: [https://example.org/conferences/]   # pages that link to editions
      urls: [https://example.org/2024/]          # known edition pages
      follow_next: true                # follow links from an edition to newer editions

A page counts only if its title or text matches the series patterns, and, for a
template URL, contains the year. Missing pages are not errors.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from confagg.extract import extract_page, validate
from confagg.models import Edition, Series, SourceConfig
from confagg.sources.base import Context, SourceResult, edition_from_extracted, register
from confagg.sources.indico import fetch_event, indico_event_from_url

log = logging.getLogger(__name__)

_YEAR_IN = re.compile(r"(?<!\d)(20\d\d)(?!\d)")
MAX_FOLLOW = 12
MAX_HUB_LINKS = 40


@dataclass
class _Candidate:
    url: str
    year: int | None
    strategy: str
    require_year: bool = False


def _year_from(text: str) -> int | None:
    years = [int(y) for y in _YEAR_IN.findall(text)]
    return max(years) if years else None


def _link_matches(series: Series, url: str, text: str) -> bool:
    """Loose test for links. The linked page itself is checked strictly later."""
    return series.matches(text) or series.url_mentions(url)


def visit(series: Series, cand: _Candidate, ctx: Context) -> tuple[Edition | None, list, list]:
    """Fetch one candidate page. Return (edition, links on page, warnings)."""
    indico = indico_event_from_url(cand.url)
    if indico is not None:
        ed = fetch_event(indico[0], indico[1], series, ctx)
        return ed, [], []
    ex = extract_page(cand.url, ctx.fetcher, cand.year, title_check=series.matches)
    if ex is None:
        return None, [], []
    head = f"{ex.title or ''} {ex.text_head}"
    if not series.matches(head):
        log.debug("%s: page %s does not match the series", series.key, cand.url)
        return None, [], []
    if cand.require_year and cand.year is not None and str(cand.year) not in head:
        log.debug("%s: page %s does not mention %s", series.key, cand.url, cand.year)
        return None, [], []
    ex = validate(ex, cand.year)
    ed = edition_from_extracted(series, ex, cand.year, ctx)
    return ed, ex.links, ex.warnings


@register("html")
def collect(series: Series, cfg: SourceConfig, ctx: Context) -> SourceResult:
    result = SourceResult()
    cands: list[_Candidate] = []

    years = range(
        ctx.today.year - int(cfg.option("years_back", 3)),
        ctx.today.year + int(cfg.option("years_ahead", 2)) + 1,
    )
    for tpl in cfg.option("templates", []) or []:
        if "{n}" in tpl:
            # Edition-number templates, e.g. https://{n}.icddps.org/
            lo, hi = cfg.option("numbers", [1, 20])
            for n in range(int(lo), int(hi) + 1):
                cands.append(_Candidate(tpl.format(n=n), None, f"html:template:{tpl}"))
            continue
        for y in years:
            url = tpl.format(year=y, yy=f"{y % 100:02d}")
            cands.append(_Candidate(url, y, f"html:template:{tpl}", require_year=True))

    for hub in cfg.option("hubs", []) or []:
        sid = f"html:hub:{hub}"
        result.strategy_hits.setdefault(sid, 0)
        for url, text in _hub_links(series, hub, ctx)[:MAX_HUB_LINKS]:
            cands.append(_Candidate(url, _year_from(f"{text} {url}"), sid))

    for url in cfg.option("urls", []) or []:
        cands.append(_Candidate(url, _year_from(url), f"html:url:{url}"))

    follow_next = bool(cfg.option("follow_next", True))
    seen: set[str] = set()
    followed = 0
    while cands:
        cand = cands.pop(0)
        norm = cand.url.rstrip("/")
        if norm in seen:
            continue
        seen.add(norm)
        result.strategy_hits.setdefault(cand.strategy, 0)
        ed, links, warns = visit(series, cand, ctx)
        result.warnings.extend(f"{series.key}: {w}" for w in warns)
        if ed is None:
            continue
        result.strategy_hits[cand.strategy] += 1
        result.editions.append(ed)
        if not follow_next or followed >= MAX_FOLLOW:
            continue
        # Announcements of the next edition often appear on the previous edition's site.
        for url, text in links:
            y = _year_from(f"{text} {url}")
            if y is None or y <= ed.year or url.rstrip("/") in seen:
                continue
            if _link_matches(series, url, text):
                followed += 1
                cands.append(_Candidate(url, y, "html:follow-next"))
    return result


def _hub_links(series: Series, hub: str, ctx: Context) -> list[tuple[str, str]]:
    from confagg.extract import page_links, soup_of

    page = ctx.fetcher.get(hub)
    if page is None or not page.ok:
        return []
    out = []
    for url, text in page_links(soup_of(page.text), page.url):
        if _link_matches(series, url, text):
            out.append((url, text))
    return out
