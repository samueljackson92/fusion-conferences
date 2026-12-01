"""Data model for conference series and editions."""

from __future__ import annotations

import re
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class Confidence(StrEnum):
    """How much a reader can trust a value."""

    CONFIRMED = "confirmed"  # structured data (Indico API, iCal, JSON-LD) or manual entry
    PARSED = "parsed"  # free-text heuristics on a web page
    ESTIMATED = "estimated"  # projected from the cadence of the series


# Lower rank = higher priority when two sources give the same field.
SOURCE_RANK: dict[str, int] = {
    "manual": 0,
    "indico": 1,
    "ics": 2,
    "jsonld": 2,
    "text": 3,
    "estimate": 9,
}

EDITION_FIELDS = (
    "title",
    "number",
    "start",
    "end",
    "location",
    "abstract_deadline",
    "url",
)


class SourceConfig(BaseModel):
    """One discovery method for a series. The `type` selects the adapter."""

    type: str
    model_config = {"extra": "allow"}

    def option(self, name: str, default: Any = None) -> Any:
        extra = self.model_extra or {}
        return extra.get(name, default)


class Series(BaseModel):
    """A recurring conference."""

    key: str
    name: str
    acronym: str
    url: str | None = None
    cadence: str = "irregular"  # annual | biennial | biennial-odd | biennial-even | irregular
    # Regular expressions. A page or Indico event must match one of them to count as
    # an edition of this series. The acronym and name are always included.
    match: list[str] = Field(default_factory=list)
    # Regular expressions that exclude false matches (e.g. a luncheon at the conference).
    exclude: list[str] = Field(default_factory=list)
    sources: list[SourceConfig] = Field(default_factory=list)

    def match_patterns(self) -> list[re.Pattern[str]]:
        pats = [re.compile(p, re.IGNORECASE) for p in (re.escape(self.name), *self.match)]
        # The acronym is case-sensitive: "SOFT" must not match the word "soft".
        pats.append(re.compile(rf"(?<![A-Za-z]){re.escape(self.acronym)}(?![a-z])"))
        return pats

    def url_mentions(self, url: str) -> bool:
        """True if the acronym is in a URL, e.g. icddps2019.sciencesconf.org."""
        token = re.sub(r"[^a-z0-9]", "", self.acronym.lower())
        return len(token) >= 3 and token in re.sub(r"[^a-z0-9]", "", url.lower())

    def matches(self, text: str) -> bool:
        norm = " ".join(text.split())
        if any(re.search(p, norm, re.IGNORECASE) for p in self.exclude):
            return False
        return any(p.search(norm) for p in self.match_patterns())


class Edition(BaseModel):
    """One meeting of a series."""

    series_key: str
    year: int
    number: int | None = None
    title: str | None = None
    start: date | None = None
    end: date | None = None
    location: str | None = None
    abstract_deadline: date | None = None
    url: str | None = None
    # Name of the source that gave each field (see SOURCE_RANK).
    field_sources: dict[str, str] = Field(default_factory=dict)
    source_urls: list[str] = Field(default_factory=list)
    fetched_at: datetime | None = None
    note: str | None = None

    @property
    def key(self) -> tuple[str, int]:
        return (self.series_key, self.year)

    def confidence(self, field: str) -> Confidence | None:
        src = self.field_sources.get(field)
        if src is None:
            return None
        if src == "estimate":
            return Confidence.ESTIMATED
        if src == "text":
            return Confidence.PARSED
        return Confidence.CONFIRMED

    @property
    def overall_confidence(self) -> Confidence:
        """Lowest confidence of the date fields."""
        levels = [self.confidence(f) for f in ("start", "abstract_deadline")]
        if Confidence.ESTIMATED in levels:
            return Confidence.ESTIMATED
        if Confidence.PARSED in levels:
            return Confidence.PARSED
        return Confidence.CONFIRMED

    def is_past(self, today: date) -> bool:
        last = self.end or self.start
        return last is not None and last < today


class Override(BaseModel):
    """One entry in data/overrides.yaml."""

    series: str
    year: int
    number: int | None = None
    title: str | None = None
    start: date | None = None
    end: date | None = None
    location: str | None = None
    abstract_deadline: date | None = None
    url: str | None = None
    note: str | None = None
    ref: str | None = None  # where the manual value comes from
