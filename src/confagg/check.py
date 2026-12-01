"""Health report: what needs a person to look at it."""

from __future__ import annotations

from datetime import date, timedelta

from confagg.models import Edition, Series
from confagg.pipeline import RunState

LOOKAHEAD_DAYS = 455  # about 15 months


def report(series_list: list[Series], editions: list[Edition], state: RunState, today: date) -> str:
    """Return a Markdown report. An empty string means that all is in order."""
    items: dict[str, list[str]] = {
        "No confirmed date for the next edition": [],
        "Upcoming edition without an abstract deadline": [],
        "Values that changed in the last fetch": [],
        "Discovery strategies that found nothing in the last runs": [],
        "Warnings from the last fetch": [],
    }
    horizon = today + timedelta(days=LOOKAHEAD_DAYS)
    for s in series_list:
        own = [e for e in editions if e.series_key == s.key]
        confirmed_future = [
            e
            for e in own
            if not e.is_past(today) and e.field_sources.get("start") not in (None, "estimate")
        ]
        estimates = [e for e in own if e.field_sources.get("start") == "estimate"]
        if not confirmed_future:
            if estimates and estimates[0].start and estimates[0].start <= horizon:
                items["No confirmed date for the next edition"].append(
                    f"**{s.acronym}**: expected about {estimates[0].start:%b %Y}. "
                    f"Add the URL of the new edition to `data/overrides.yaml` "
                    f"or a new discovery method to `conferences.yaml`."
                )
            elif not estimates and s.cadence == "irregular":
                items["No confirmed date for the next edition"].append(
                    f"**{s.acronym}**: no future edition known (irregular series)."
                )
        for e in confirmed_future:
            if e.abstract_deadline is None and e.start and e.start <= horizon:
                items["Upcoming edition without an abstract deadline"].append(
                    f"**{s.acronym} {e.year}** ({e.start:%d %b %Y}): {e.url or 'no URL'}"
                )
    for c in state.changes:
        items["Values that changed in the last fetch"].append(
            f"{c['series_key']} {c['year']} `{c['field']}`: {c['old']} → {c['new']}"
        )
    for sid in state.dead_strategies():
        items["Discovery strategies that found nothing in the last runs"].append(f"`{sid}`")
    items["Warnings from the last fetch"].extend(state.warnings)

    parts = []
    for title, lines in items.items():
        if lines:
            parts.append(f"### {title}\n\n" + "\n".join(f"- {line}" for line in lines))
    if not parts:
        return ""
    header = f"## Conference data report ({today.isoformat()})\n\nLast fetch: {state.last_run}\n"
    return header + "\n\n" + "\n\n".join(parts) + "\n"
