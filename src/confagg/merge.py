"""Merge editions from many sources, field by field."""

from __future__ import annotations

from dataclasses import dataclass

from confagg.models import EDITION_FIELDS, SOURCE_RANK, Edition

# Values from these sources are made again on every run, so they are never carried over.
_NOT_CARRIED = {"manual", "estimate"}


@dataclass
class Change:
    series_key: str
    year: int
    field: str
    old: object
    new: object


def _rank(ed: Edition, field: str) -> int:
    return SOURCE_RANK.get(ed.field_sources.get(field, ""), 5)


def _carried(prev: Edition) -> Edition | None:
    """Copy of a cached edition without manual and estimated values."""
    keep = {f for f in EDITION_FIELDS if prev.field_sources.get(f) not in _NOT_CARRIED}
    keep = {f for f in keep if getattr(prev, f) is not None}
    if not keep & {"start", "abstract_deadline", "url"}:
        return None
    data = prev.model_dump()
    for f in EDITION_FIELDS:
        if f not in keep:
            data[f] = None
    data["field_sources"] = {f: s for f, s in prev.field_sources.items() if f in keep}
    return Edition.model_validate(data)


def _automatic(ed: Edition) -> bool:
    return any(src not in _NOT_CARRIED for src in ed.field_sources.values())


def merge(
    fresh: list[Edition], previous: list[Edition] | None = None
) -> tuple[list[Edition], list[Change]]:
    """Combine `fresh` editions (this run) with `previous` (the cache).

    For each field the source with the best rank wins. An edition that no
    automatic source returned in this run keeps its cached values, so a failed
    fetch or a dead website does not delete history. An edition that was read
    again is replaced by the new data (changes are reported).
    """
    groups: dict[tuple[str, int], list[Edition]] = {}
    for ed in fresh:
        groups.setdefault(ed.key, []).append(ed)
    prev_by_key = {ed.key: ed for ed in previous or []}
    fresh_keys = {k for k, eds in groups.items() if any(_automatic(e) for e in eds)}
    for key, prev in prev_by_key.items():
        if key in fresh_keys:
            continue  # this run read the edition: its data replaces the cache
        carried = _carried(prev)
        if carried is not None:
            groups.setdefault(key, []).append(carried)

    merged: list[Edition] = []
    for key, eds in groups.items():
        out = Edition(series_key=key[0], year=key[1])
        for f in EDITION_FIELDS:
            best: Edition | None = None
            for ed in eds:
                if getattr(ed, f) is None:
                    continue
                if best is None or _rank(ed, f) < _rank(best, f):
                    best = ed
            if best is not None:
                setattr(out, f, getattr(best, f))
                out.field_sources[f] = best.field_sources.get(f, "text")
        if out.start and out.end and out.end < out.start:
            out.end = out.start
        urls: list[str] = []
        for ed in eds:
            urls.extend(u for u in ed.source_urls if u not in urls)
        out.source_urls = urls
        times = [ed.fetched_at for ed in eds if ed.fetched_at]
        out.fetched_at = max(times) if times else None
        out.note = next((ed.note for ed in eds if ed.note), None)
        merged.append(out)

    changes: list[Change] = []
    for ed in merged:
        prev = prev_by_key.get(ed.key)
        if prev is None:
            continue
        for f in ("start", "end", "abstract_deadline", "location"):
            old, new = getattr(prev, f), getattr(ed, f)
            if old != new and old is not None:
                changes.append(Change(ed.series_key, ed.year, f, old, new))
    merged.sort(key=lambda e: (e.series_key, e.year))
    return merged, changes
