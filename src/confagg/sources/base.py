"""Source adapter protocol and registry.

To add a new kind of source, write a function with the `Collector` signature and
decorate it with `@register("name")`. Then use `type: name` in conferences.yaml.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime

from confagg.extract import Extracted
from confagg.http import FetcherProtocol
from confagg.models import Edition, Series, SourceConfig


@dataclass
class Context:
    fetcher: FetcherProtocol
    today: date
    now: datetime


@dataclass
class SourceResult:
    editions: list[Edition] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # strategy id -> number of editions it found in this run (0 = possibly broken)
    strategy_hits: dict[str, int] = field(default_factory=dict)

    def extend(self, other: SourceResult) -> None:
        self.editions.extend(other.editions)
        self.warnings.extend(other.warnings)
        for k, v in other.strategy_hits.items():
            self.strategy_hits[k] = self.strategy_hits.get(k, 0) + v


Collector = Callable[[Series, SourceConfig, Context], SourceResult]

_REGISTRY: dict[str, Collector] = {}


def register(name: str) -> Callable[[Collector], Collector]:
    def deco(fn: Collector) -> Collector:
        _REGISTRY[name] = fn
        return fn

    return deco


def get_collector(name: str) -> Collector:
    try:
        return _REGISTRY[name]
    except KeyError:
        known = ", ".join(sorted(_REGISTRY))
        raise ValueError(f"Unknown source type {name!r}. Known types: {known}") from None


_ORDINALS = {
    w: i + 1
    for i, w in enumerate(
        [
            "first",
            "second",
            "third",
            "fourth",
            "fifth",
            "sixth",
            "seventh",
            "eighth",
            "ninth",
            "tenth",
            "eleventh",
            "twelfth",
            "thirteenth",
            "fourteenth",
            "fifteenth",
            "sixteenth",
            "seventeenth",
            "eighteenth",
            "nineteenth",
            "twentieth",
        ]
    )
}


def edition_number(title: str | None) -> int | None:
    """Read an edition number from a title: '6th', 'Sixth', 'ICDDPS-7', '(SOFT 34)'."""
    if not title:
        return None
    m = re.search(r"\b(\d{1,3})\s*(st|nd|rd|th)\b", title, re.I)
    if m:
        return int(m.group(1))
    for word, n in _ORDINALS.items():
        if re.search(rf"\b{word}\b", title, re.I):
            return n
    m = re.search(r"\b[A-Z]{3,}-(\d{1,2})\b", title)
    if m:
        return int(m.group(1))
    return None


def clean_title(series: Series, title: str | None) -> str | None:
    """Keep the part of a page title that names the series. "Home" gives None."""
    if not title:
        return None
    for part in re.split(r"\s+\|\s+", title):
        if series.matches(part):
            return part.strip()
    return None


def edition_from_extracted(
    series: Series, ex: Extracted, year: int | None, ctx: Context
) -> Edition | None:
    year = ex.start.year if ex.start else year
    if year is None:
        return None
    title = clean_title(series, ex.title)
    sources = {f: m for f, m in ex.methods.items() if getattr(ex, f, None) is not None}
    sources.pop("title", None)
    if title:
        sources["title"] = "text"
    sources["url"] = "text"
    return Edition(
        series_key=series.key,
        year=year,
        number=edition_number(title),
        title=title,
        start=ex.start,
        end=ex.end,
        location=ex.location,
        abstract_deadline=ex.abstract_deadline,
        url=ex.url,
        field_sources=sources,
        source_urls=[ex.url],
        fetched_at=ctx.now,
    )
