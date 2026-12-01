"""Command line: confagg fetch | build | check | all."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from pathlib import Path

from confagg import config
from confagg.build import build_site
from confagg.check import report
from confagg.http import Fetcher
from confagg.pipeline import RunState, fetch, finalize, load_editions, now_for, save_editions
from confagg.sources import Context


def _today(value: str | None) -> date:
    return date.fromisoformat(value) if value else date.today()


def cmd_fetch(args: argparse.Namespace) -> int:
    today = _today(args.today)
    series = config.load_series()
    if args.series:
        series = [s for s in series if s.key in args.series]
    overrides = config.load_overrides()
    previous = load_editions(config.EDITIONS_PATH)
    state = RunState.load(config.STATE_PATH)
    ctx = Context(fetcher=Fetcher(), today=today, now=now_for(today))
    merged, changes = fetch(series, overrides, ctx, previous, state)
    if args.series:  # keep the cached editions of the other series
        others = [e for e in previous if e.series_key not in set(args.series)]
        merged = sorted(others + merged, key=lambda e: (e.series_key, e.year))
    save_editions(config.EDITIONS_PATH, merged)
    state.save(config.STATE_PATH)
    n_warn = len(state.warnings)
    print(f"Fetched {len(merged)} editions; {len(changes)} changed values; {n_warn} warnings.")
    return 0


def _final(today: date):
    series = config.load_series()
    cached = load_editions(config.EDITIONS_PATH)
    editions = finalize(series, cached, config.load_overrides(), today)
    return series, editions


def cmd_build(args: argparse.Namespace) -> int:
    today = _today(args.today)
    series, editions = _final(today)
    state = RunState.load(config.STATE_PATH)
    out = Path(args.out)
    build_site(series, editions, out, today, state.last_run)
    print(f"Wrote {out}/index.html with {len(editions)} editions.")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    today = _today(args.today)
    series, editions = _final(today)
    text = report(series, editions, RunState.load(config.STATE_PATH), today)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    print(text or "All conference data is in order.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="confagg", description=__doc__)
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("fetch", help="get dates from all sources and update data/editions.json")
    p.add_argument("--series", nargs="*", help="only these series keys")
    p.add_argument("--today", help="simulate a date (YYYY-MM-DD)")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("build", help="render the static site (no network access)")
    p.add_argument("--out", default=str(config.SITE_DIR))
    p.add_argument("--today", help="simulate a date (YYYY-MM-DD)")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("check", help="report data that needs attention")
    p.add_argument("--output", help="also write the Markdown report to this file")
    p.add_argument("--today", help="simulate a date (YYYY-MM-DD)")
    p.set_defaults(func=cmd_check)

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
