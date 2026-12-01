"""Merge priority, cache behaviour, estimates, and the health report in future years."""

from datetime import UTC, date, datetime

from confagg.check import report
from confagg.estimate import next_expected
from confagg.merge import merge
from confagg.models import Edition, Override, Series
from confagg.pipeline import RunState, finalize

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def ed(year, src="text", **kw) -> Edition:
    fields = {k: v for k, v in kw.items()}
    return Edition(
        series_key="soft",
        year=year,
        field_sources={k: src for k in fields},
        fetched_at=NOW,
        **fields,
    )


SOFT = Series(
    key="soft", name="Symposium on Fusion Technology", acronym="SOFT", cadence="biennial-even"
)


def test_priority_per_field():
    a = ed(2026, "text", start=date(2026, 9, 20), abstract_deadline=date(2026, 3, 10))
    b = ed(2026, "indico", start=date(2026, 9, 21), end=date(2026, 9, 25))
    (m,), _ = merge([a, b])
    assert m.start == date(2026, 9, 21) and m.field_sources["start"] == "indico"
    assert (
        m.abstract_deadline == date(2026, 3, 10) and m.field_sources["abstract_deadline"] == "text"
    )


def test_cache_keeps_editions_that_were_not_fetched():
    old = ed(2018, "text", start=date(2018, 9, 16))
    merged, changes = merge([], [old])
    assert [m.start for m in merged] == [date(2018, 9, 16)] and not changes


def test_fresh_fetch_replaces_cache_and_reports_change():
    old = ed(2026, "text", start=date(2026, 9, 21), abstract_deadline=date(2026, 9, 1))
    new = ed(2026, "text", start=date(2026, 9, 21))
    (m,), changes = merge([new], [old])
    assert m.abstract_deadline is None
    assert [(c.field, c.old, c.new) for c in changes] == [
        ("abstract_deadline", date(2026, 9, 1), None)
    ]


def test_manual_values_are_not_carried():
    old = ed(2026, "manual", start=date(2026, 9, 21))
    merged, _ = merge([], [old])
    assert merged == []


def test_overrides_win_in_finalize():
    cached = [ed(2026, "text", start=date(2026, 9, 20), end=date(2026, 9, 25))]
    o = Override(series="soft", year=2026, start=date(2026, 9, 21), location="Aix-en-Provence")
    (m, *_rest) = finalize([SOFT], cached, [o], date(2026, 1, 1))
    assert (m.start, m.end, m.location) == (date(2026, 9, 21), date(2026, 9, 25), "Aix-en-Provence")
    assert m.field_sources["start"] == "manual"


def test_estimate_respects_parity_and_month():
    history = [
        ed(2022, start=date(2022, 9, 11), abstract_deadline=date(2022, 3, 1)),
        ed(2024, start=date(2024, 9, 22), abstract_deadline=date(2024, 3, 15)),
    ]
    est = next_expected(SOFT, history, date(2025, 1, 1))
    assert est is not None and est.year == 2026 and est.start == date(2026, 9, 1)
    assert est.field_sources["start"] == "estimate"
    assert est.abstract_deadline is not None and est.abstract_deadline.month == 3
    # Once 2026 is known, no estimate.
    history.append(ed(2026, start=date(2026, 9, 21)))
    assert next_expected(SOFT, history, date(2026, 1, 1)) is None


def test_future_years_simulation():
    """Pretend it is 2027 and 2028: the report must name SOFT until 2028 is found."""
    cached = [
        ed(2024, start=date(2024, 9, 22), end=date(2024, 9, 27)),
        ed(
            2026,
            start=date(2026, 9, 21),
            end=date(2026, 9, 25),
            abstract_deadline=date(2026, 3, 10),
        ),
    ]
    state = RunState()

    eds = finalize([SOFT], cached, [], date(2027, 9, 1))
    est = [e for e in eds if e.field_sources.get("start") == "estimate"]
    assert [e.year for e in est] == [2028]
    assert "**SOFT**: expected about Sep 2028" in report([SOFT], eds, state, date(2027, 9, 1))

    # Early 2027: the 2028 edition is more than 15 months away, so no alarm yet.
    eds = finalize([SOFT], cached, [], date(2027, 1, 15))
    assert "SOFT" not in report([SOFT], eds, state, date(2027, 1, 15))

    # In 2028 the site of SOFT 2028 is found, but without a deadline.
    found = ed(
        2028, start=date(2028, 9, 18), end=date(2028, 9, 22), url="https://soft2028.example/"
    )
    eds = finalize([SOFT], [*cached, found], [], date(2028, 3, 1))
    text = report([SOFT], eds, state, date(2028, 3, 1))
    assert "Upcoming edition without an abstract deadline" in text and "SOFT 2028" in text
    assert not [e for e in eds if e.field_sources.get("start") == "estimate"]


def test_dead_strategies_are_reported():
    state = RunState(strategies={"soft html:template:https://www.soft{year}.eu/": {"misses": 3}})
    assert "soft{year}.eu" in report([], [], state, date(2026, 12, 1))


def test_series_links_prefer_next_then_latest_edition():
    from confagg.build import series_links

    eds = [
        ed(2024, start=date(2024, 9, 22), url="https://old.example/"),
        ed(2026, start=date(2026, 9, 21), url="https://new.example/"),
    ]
    assert series_links([SOFT], eds, date(2026, 1, 1)) == {"soft": "https://new.example/"}
    assert series_links([SOFT], eds[:1], date(2026, 1, 1)) == {"soft": "https://old.example/"}
    assert series_links([SOFT], [], date(2026, 1, 1)) == {}
