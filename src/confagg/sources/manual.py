"""Manual source: entries from data/overrides.yaml.

An entry can give all fields, or only `series`, `year` and `url`. In the second
case the page at `url` is read automatically (Indico or generic HTML).
"""

from __future__ import annotations

from confagg.extract import extract_page, validate
from confagg.models import EDITION_FIELDS, Edition, Override, Series
from confagg.sources.base import Context, edition_from_extracted
from confagg.sources.indico import fetch_event, indico_event_from_url


def override_to_edition(o: Override, now=None) -> Edition:
    values = {f: getattr(o, f) for f in EDITION_FIELDS if getattr(o, f) is not None}
    return Edition(
        series_key=o.series,
        year=o.year,
        **values,
        field_sources={f: "manual" for f in values},
        source_urls=[o.ref] if o.ref else [],
        fetched_at=now,
        note=o.note,
    )


def seed_editions(
    series: Series, overrides: list[Override], ctx: Context
) -> tuple[list[Edition], list[str]]:
    """Read the pages of overrides that give a URL but no dates."""
    out: list[Edition] = []
    warnings: list[str] = []
    for o in overrides:
        if o.series != series.key or not o.url or o.start is not None:
            continue
        indico = indico_event_from_url(o.url)
        if indico is not None:
            ed = fetch_event(indico[0], indico[1], series, ctx)
        else:
            ex = extract_page(o.url, ctx.fetcher, o.year, title_check=series.matches)
            if ex is None:
                warnings.append(f"{series.key}: cannot read seed URL {o.url}")
                continue
            ex = validate(ex, o.year)
            warnings.extend(f"{series.key}: {w}" for w in ex.warnings)
            ed = edition_from_extracted(series, ex, o.year, ctx)
        if ed is not None:
            ed.year = o.year  # the override defines which edition this is
            out.append(ed)
    return out, warnings
