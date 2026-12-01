"""Discovery: Indico, URL templates, hubs, follow-next, seeds, and drift."""

from datetime import date

from confagg.config import load_series
from confagg.models import Override, Series, SourceConfig
from confagg.sources import get_collector
from confagg.sources.indico import call_for_abstracts_deadline
from confagg.sources.manual import seed_editions
from tests.helpers import html_page

IAEA = "https://conferences.iaea.org"


def _indico_event(eid, title, start, end, desc="", tz="Europe/Vienna"):
    return {
        "results": [
            {
                "id": str(eid),
                "title": title,
                "startDate": {"date": start, "time": "08:00:00", "tz": "Europe/Zurich"},
                "endDate": {"date": end, "time": "18:00:00", "tz": "Europe/Zurich"},
                "timezone": tz,
                "location": "Fudan University, Shanghai, China",
                "url": f"{IAEA}/event/{eid}/",
                "description": desc,
            }
        ]
    }


FDPVA = Series(
    key="iaea-fdpva",
    name="IAEA Technical Meeting on Fusion Data Processing, Validation and Analysis",
    acronym="FDPVA",
    match=["Fusion Data Processing,? Validation and Analysis"],
    cadence="biennial-odd",
)


def test_indico_search_and_category(make_ctx):
    cfg = SourceConfig(
        type="indico", servers=[IAEA], search=["Fusion Data Processing"], categories=[1]
    )
    title6 = "Sixth IAEA Technical Meeting on Fusion Data Processing, Validation and Analysis"
    title7 = "Seventh IAEA Technical Meeting on Fusion Data Processing, Validation and Analysis"
    desc = "<p><strong>30 May 2025</strong> Deadline for submission of abstracts.</p>"
    ctx = make_ctx(
        {
            f"{IAEA}/export/event/search/Fusion%20Data%20Processing.json": {
                "results": [{"id": 393, "title": title6}]
            },
            f"{IAEA}/export/categ/1.json?from=2014-12-04&to=2030-11-30": {
                "results": [
                    {"id": 501, "title": title7},
                    {"id": 438, "title": "Women in Fusion luncheon"},
                ]
            },
            f"{IAEA}/export/event/393.json": _indico_event(
                393, title6, "2025-09-09", "2025-09-12", desc
            ),
            f"{IAEA}/export/event/501.json": _indico_event(501, title7, "2027-09-21", "2027-09-24"),
        }
    )
    res = get_collector("indico")(FDPVA, cfg, ctx)
    eds = {e.year: e for e in res.editions}
    assert set(eds) == {2025, 2027}
    assert (eds[2025].start, eds[2025].end) == (date(2025, 9, 9), date(2025, 9, 12))
    assert eds[2025].abstract_deadline == date(2025, 5, 30)
    assert eds[2025].number == 6 and eds[2027].number == 7
    assert eds[2025].field_sources["start"] == "indico"
    assert res.strategy_hits == {
        f"indico:{IAEA}:search:Fusion Data Processing": 1,
        f"indico:{IAEA}:category:1": 1,
    }


def test_call_for_abstracts_rules():
    start = date(2025, 10, 13)
    ok = [
        "Call for Synopses",
        "Opening day",
        "1 Mar 2025, 00:00",
        "Submission deadline",
        "14 Mar 2025, 23:59",
    ]
    assert call_for_abstracts_deadline(ok, start) == date(2025, 3, 14)
    manual_close = ok[:-1] + ["22 Sept 2025, 11:34"]
    assert call_for_abstracts_deadline(manual_close, start) is None
    post = ["FEC 2025: Call for Post-Deadline Synopses", *ok[1:]]
    assert call_for_abstracts_deadline(post, start) is None


def test_html_templates_need_series_and_year(make_ctx, soft_series):
    cfg = SourceConfig(
        type="html", templates=["https://soft{year}.org/"], years_back=2, years_ahead=1
    )
    ctx = make_ctx(
        {
            "https://soft2026.org/": html_page(
                "SOFT 2026 - 34th Symposium on Fusion Technology",
                "<p>Aix-en-Provence, From September 21 to 25, 2026</p>",
            ),
            # A parked domain that answers for every year: no series, no year.
            "https://soft2025.org/": html_page("Domain for sale", "<p>Buy this domain</p>"),
            # The right series but a page for another year (redirect to the newest).
            "https://soft2024.org/": html_page(
                "SOFT 2026", "<p>Symposium on Fusion Technology</p>"
            ),
        }
    )
    res = get_collector("html")(soft_series, cfg, ctx)
    assert [(e.year, e.start) for e in res.editions] == [(2026, date(2026, 9, 21))]


def test_hub_and_follow_next(make_ctx):
    icddps = Series(
        key="icddps",
        name="International Conference on Data-Driven Plasma Science",
        acronym="ICDDPS",
        match=["Data[- ]Driven Plasma Science"],
    )
    cfg = SourceConfig(type="html", hubs=["https://hub.example.org/previous"])
    ctx = make_ctx(
        {
            "https://hub.example.org/previous": html_page(
                "Previous",
                "<a href='https://icddps2019.sciencesconf.org'>icddps2019.sciencesconf.org</a>"
                "<a href='https://unrelated.example.org'>Other</a>",
            ),
            "https://icddps2019.sciencesconf.org": html_page(
                "2nd International Conference on Data Driven Plasma Science",
                "<p>Marseille, France 13-17 May 2019</p>"
                "<a href='https://8.icddps.org/'>ICDDPS-8 2027 announced</a>",
            ),
            "https://8.icddps.org/": html_page(
                "ICDDPS-8 · Data-Driven Plasma Science · Daejeon 2027",
                "<p>5–9 April 2027, KAIST</p>",
            ),
        }
    )
    res = get_collector("html")(icddps, cfg, ctx)
    got = sorted((e.year, e.start) for e in res.editions)
    assert got == [(2019, date(2019, 5, 13)), (2027, date(2027, 4, 5))]
    assert "https://unrelated.example.org" not in ctx.fetcher.requested


def test_drift_dead_template_falls_back_to_hub(make_ctx, soft_series):
    """The template host is gone, but a hub page still links to the new site."""
    cfg = SourceConfig(
        type="html",
        templates=["https://www.soft{year}.eu/"],
        hubs=["https://fusion.example.org/events"],
        years_back=0,
        years_ahead=2,
    )
    ctx = make_ctx(
        {
            "https://fusion.example.org/events": html_page(
                "Events", "<a href='https://new-host.example.com/soft-2028/'>SOFT 2028</a>"
            ),
            "https://new-host.example.com/soft-2028/": html_page(
                "35th Symposium on Fusion Technology", "<p>14–18 September 2028</p>"
            ),
        },
        today=date(2027, 1, 10),
    )
    res = get_collector("html")(soft_series, cfg, ctx)
    assert [(e.year, e.start) for e in res.editions] == [(2028, date(2028, 9, 14))]
    assert res.strategy_hits["html:template:https://www.soft{year}.eu/"] == 0
    assert res.strategy_hits["html:hub:https://fusion.example.org/events"] == 1


def test_seed_url_from_overrides(make_ctx, soft_series):
    ctx = make_ctx(
        {
            "https://soft2028.example/": html_page(
                "SOFT 2028", "<h1>Symposium on Fusion Technology</h1><p>14–18 September 2028</p>"
            )
        }
    )
    eds, warns = seed_editions(
        soft_series, [Override(series="soft", year=2028, url="https://soft2028.example/")], ctx
    )
    assert [(e.year, e.start) for e in eds] == [(2028, date(2028, 9, 14))] and not warns


def test_registry_is_valid():
    series = load_series()
    assert len({s.key for s in series}) == len(series)
    for s in series:
        assert s.sources, s.key
        for cfg in s.sources:
            get_collector(cfg.type)  # raises for unknown types


def test_acronym_is_case_sensitive(soft_series):
    assert soft_series.matches("SOFT 2026")
    assert not soft_series.matches("Download our soft drinks menu")
    assert soft_series.url_mentions("https://event.fourwaves.com/soft2024")
