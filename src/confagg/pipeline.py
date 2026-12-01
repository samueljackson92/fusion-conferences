"""Run all sources, merge, keep state between runs."""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from confagg.estimate import next_expected
from confagg.merge import Change, merge
from confagg.models import Edition, Override, Series
from confagg.sources import Context, SourceResult, get_collector
from confagg.sources.manual import override_to_edition, seed_editions

log = logging.getLogger(__name__)

STRATEGY_MISS_LIMIT = 3


@dataclass
class RunState:
    """Saved in data/state.json between runs."""

    strategies: dict[str, dict] = field(default_factory=dict)  # id -> {misses, last_hit}
    last_run: str | None = None
    warnings: list[str] = field(default_factory=list)
    changes: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> RunState:
        if not path.exists():
            return cls()
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(**{k: raw.get(k, v) for k, v in cls().__dict__.items()})

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.__dict__, indent=2, default=str) + "\n", encoding="utf-8")

    def dead_strategies(self) -> list[str]:
        return sorted(
            sid for sid, s in self.strategies.items() if s.get("misses", 0) >= STRATEGY_MISS_LIMIT
        )


def load_editions(path: Path) -> list[Edition]:
    if not path.exists():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [Edition.model_validate(e) for e in raw.get("editions", [])]


def save_editions(path: Path, editions: list[Edition]) -> None:
    data = {"editions": [e.model_dump(mode="json", exclude_none=True) for e in editions]}
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def collect_series(series: Series, overrides: list[Override], ctx: Context) -> SourceResult:
    result = SourceResult()
    for cfg in series.sources:
        try:
            result.extend(get_collector(cfg.type)(series, cfg, ctx))
        except Exception as exc:  # noqa: BLE001 - one broken source must not stop the run
            log.exception("Source %s failed for %s", cfg.type, series.key)
            result.warnings.append(f"{series.key}: source {cfg.type} failed: {exc}")
    seeds, warns = seed_editions(series, overrides, ctx)
    result.editions.extend(seeds)
    result.warnings.extend(warns)
    return result


def fetch(
    series_list: list[Series],
    overrides: list[Override],
    ctx: Context,
    previous: list[Edition],
    state: RunState,
    workers: int = 4,
) -> tuple[list[Edition], list[Change]]:
    """Fetch all series. Return the new cache content and the changed values."""
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda s: collect_series(s, overrides, ctx), series_list))
    fresh: list[Edition] = []
    warnings: list[str] = []
    for series, res in zip(series_list, results, strict=True):
        log.info("%s: %d editions from sources", series.key, len(res.editions))
        fresh.extend(res.editions)
        warnings.extend(res.warnings)
        for sid, hits in res.strategy_hits.items():
            s = state.strategies.setdefault(f"{series.key} {sid}", {"misses": 0, "last_hit": None})
            if hits:
                s["misses"] = 0
                s["last_hit"] = ctx.today.isoformat()
            else:
                s["misses"] = s.get("misses", 0) + 1
    # Keep cached editions of series that still exist.
    keys = {s.key for s in series_list}
    previous = [e for e in previous if e.series_key in keys]
    merged, changes = merge(fresh, previous)
    state.last_run = ctx.now.isoformat(timespec="seconds")
    state.warnings = sorted(set(warnings))
    state.changes = [c.__dict__ for c in changes]
    return merged, changes


def finalize(
    series_list: list[Series], cached: list[Edition], overrides: list[Override], today: date
) -> list[Edition]:
    """Apply manual overrides and add estimated next editions. No network access."""
    manual = [override_to_edition(o) for o in overrides]
    editions, _ = merge(manual, cached)
    by_key = {e.key: e for e in editions}
    for series in series_list:
        own = [e for e in editions if e.series_key == series.key]
        est = next_expected(series, own, today)
        if est is None:
            continue
        existing = by_key.get(est.key)
        if existing is None:
            editions.append(est)
            by_key[est.key] = est
        else:
            for f, src in est.field_sources.items():
                if getattr(existing, f) is None:
                    setattr(existing, f, getattr(est, f))
                    existing.field_sources[f] = src
    keys = {s.key for s in series_list}
    editions = [e for e in editions if e.series_key in keys]
    editions.sort(key=lambda e: (e.start or date(e.year, 12, 31), e.series_key))
    return editions


def now_for(today: date) -> datetime:
    """A `now` that agrees with a (possibly simulated) `today`."""
    real = datetime.now().astimezone()
    if real.date() == today:
        return real
    return datetime.combine(today, real.timetz()) + timedelta(0)
