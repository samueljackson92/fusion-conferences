from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from confagg.models import Series, SourceConfig
from confagg.sources import Context
from tests.helpers import FakeFetcher


@pytest.fixture
def make_ctx():
    def _make(pages=None, today=date(2026, 12, 1)) -> Context:
        return Context(
            fetcher=FakeFetcher(pages),
            today=today,
            now=datetime(today.year, today.month, today.day, tzinfo=UTC),
        )

    return _make


@pytest.fixture
def soft_series() -> Series:
    return Series(
        key="soft",
        name="Symposium on Fusion Technology",
        acronym="SOFT",
        cadence="biennial-even",
        sources=[SourceConfig(type="html")],
    )
