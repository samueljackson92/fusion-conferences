"""Write iCalendar feeds."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from icalendar import Calendar, Event

from confagg.models import Edition, Series


def calendar_for(editions: list[Edition], series_by_key: dict[str, Series], name: str) -> bytes:
    cal = Calendar()
    cal.add("prodid", "-//confagg//fusion conference dates//EN")
    cal.add("version", "2.0")
    cal.add("x-wr-calname", name)
    stamp = datetime.now(UTC)
    for ed in editions:
        s = series_by_key[ed.series_key]
        if ed.start and ed.field_sources.get("start") != "estimate":
            ev = Event()
            ev.add("uid", f"{ed.series_key}-{ed.year}-event@confagg")
            ev.add("dtstamp", stamp)
            ev.add("summary", ed.title or f"{s.acronym} {ed.year}")
            ev.add("dtstart", ed.start)
            ev.add("dtend", (ed.end or ed.start) + timedelta(days=1))  # exclusive
            if ed.location:
                ev.add("location", ed.location)
            if ed.url:
                ev.add("url", ed.url)
                ev.add("description", ed.url)
            cal.add_component(ev)
        if ed.abstract_deadline and ed.field_sources.get("abstract_deadline") != "estimate":
            ev = Event()
            ev.add("uid", f"{ed.series_key}-{ed.year}-abstract@confagg")
            ev.add("dtstamp", stamp)
            ev.add("summary", f"Abstract deadline: {s.acronym} {ed.year}")
            ev.add("dtstart", ed.abstract_deadline)
            ev.add("dtend", ed.abstract_deadline + timedelta(days=1))
            if ed.url:
                ev.add("url", ed.url)
                ev.add("description", ed.url)
            cal.add_component(ev)
    return cal.to_ical()
