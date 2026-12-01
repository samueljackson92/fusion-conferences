"""Render the static site."""

from __future__ import annotations

import json
import shutil
from datetime import date, datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from confagg.config import ROOT
from confagg.ical import calendar_for
from confagg.models import Edition, Series

TEMPLATES = ROOT / "templates"
STATIC = ROOT / "static"


def _fmt_range(start: date | None, end: date | None, estimated: bool) -> str:
    if start is None:
        return "TBA"
    if estimated:
        return f"~{start:%b %Y} (expected)"
    end = end or start
    if start == end:
        return f"{start.day} {start:%b %Y}"
    if (start.year, start.month) == (end.year, end.month):
        return f"{start.day}–{end.day} {start:%b %Y}"
    if start.year == end.year:
        return f"{start.day} {start:%b} – {end.day} {end:%b %Y}"
    return f"{start.day} {start:%b %Y} – {end.day} {end:%b %Y}"


def _fmt_date(d: date | None, estimated: bool) -> str:
    if d is None:
        return "—"
    return f"~{d:%b %Y}" if estimated else f"{d.day} {d:%b %Y}"


def _rows(editions: list[Edition], series_by_key: dict[str, Series]) -> list[dict]:
    rows = []
    for e in editions:
        s = series_by_key[e.series_key]
        est_start = e.field_sources.get("start") == "estimate"
        est_dl = e.field_sources.get("abstract_deadline") == "estimate"
        rows.append(
            {
                "series": s,
                "ed": e,
                "dates": _fmt_range(e.start, e.end, est_start),
                "deadline": _fmt_date(e.abstract_deadline, est_dl),
                "deadline_iso": e.abstract_deadline.isoformat()
                if e.abstract_deadline and not est_dl
                else "",
                "start_iso": e.start.isoformat() if e.start else "",
                "end_iso": (e.end or e.start).isoformat() if e.start else f"{e.year}-12-31",
                "confidence": e.overall_confidence.value,
                "deadline_conf": str(e.confidence("abstract_deadline") or ""),
                "checked": e.fetched_at.date().isoformat() if e.fetched_at else "",
            }
        )
    return rows


def series_links(series_list: list[Series], editions: list[Edition], today: date) -> dict[str, str]:
    """Link each series to its next edition, else its latest edition, else `series.url`.

    Edition URLs come from the fetched data, so they stay current. A home page of a
    series often moves or does not exist (aappsdpp.org has only /DPP{year}/ pages).
    """
    links: dict[str, str] = {}
    for s in series_list:
        own = [e for e in editions if e.series_key == s.key and e.url and e.start]
        future = sorted((e for e in own if not e.is_past(today)), key=lambda e: e.start or today)
        past = sorted((e for e in own if e.is_past(today)), key=lambda e: e.start or today)
        best = future[0] if future else (past[-1] if past else None)
        url = best.url if best else s.url
        if url:
            links[s.key] = url
    return links


def build_site(
    series_list: list[Series],
    editions: list[Edition],
    out_dir: Path,
    today: date,
    last_run: str | None,
) -> None:
    series_by_key = {s.key: s for s in series_list}
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    shutil.copytree(STATIC, out_dir / "static")

    env = Environment(
        loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html", "j2"])
    )
    rows = _rows(editions, series_by_key)
    html = env.get_template("index.html.j2").render(
        series=series_list,
        links=series_links(series_list, editions, today),
        rows=rows,
        today=today.isoformat(),
        built=datetime.now().astimezone().strftime("%d %b %Y %H:%M %Z"),
        last_run=last_run,
    )
    (out_dir / "index.html").write_text(html, encoding="utf-8")

    data = {
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "series": [
            s.model_dump(include={"key", "name", "acronym", "url", "cadence"}) for s in series_list
        ],
        "editions": [
            {
                **e.model_dump(mode="json", exclude_none=True, exclude={"source_urls"}),
                "confidence": e.overall_confidence.value,
            }
            for e in editions
        ],
    }
    (out_dir / "data.json").write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    (out_dir / "calendar.ics").write_bytes(
        calendar_for(editions, series_by_key, "Fusion conferences")
    )
    for s in series_list:
        own = [e for e in editions if e.series_key == s.key]
        (out_dir / f"calendar-{s.key}.ics").write_bytes(calendar_for(own, series_by_key, s.acronym))
    (out_dir / ".nojekyll").write_text("")
